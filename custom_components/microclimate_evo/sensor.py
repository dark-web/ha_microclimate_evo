"""Readings and schedule settings, plus raw pin values (disabled by default)."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    CONF_MODEL,
    MAX_LENGTH_STATE_STATE,
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity
from .pins import (
    CLOCK_PINS,
    CONTROLS,
    HEAT_CHANNELS,
    HEAT_TYPES,
    MODE_DAY_NIGHT,
    MODE_PERIODIC,
    MODES,
    PERIODIC_DURATION_PIN,
    PERIODIC_INTERVAL_PIN,
    SWITCHED_CHANNEL,
    SWITCHED_TEMPERATURE_PIN,
    SWITCHED_TYPES,
    Channel,
    clock_time,
    is_celsius,
    number,
    setpoint,
)
from .schedule import schedule_attributes


@dataclass(frozen=True, kw_only=True)
class EvoSensorDescription(SensorEntityDescription):
    pin: str
    convert: Callable[[Any], float | str | None]
    channel: Channel
    only_in_modes: tuple[int, ...] = ()


def _time_text(value: Any) -> str | None:
    parsed: time | None = clock_time(value)
    return parsed.isoformat("minutes") if parsed else None


def _descriptions(pins: dict[str, Any], model: str) -> list[EvoSensorDescription]:
    unit = UnitOfTemperature.CELSIUS if is_celsius(pins) else UnitOfTemperature.FAHRENHEIT
    temperature: dict[str, Any] = {
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
        "native_unit_of_measurement": unit,
        "suggested_display_precision": 1,
    }
    found: list[EvoSensorDescription] = []

    def add(key: str, pin: str, convert: Callable[[Any], Any], channel: Channel, **kwargs: Any) -> None:
        if pin in pins:
            found.append(
                EvoSensorDescription(
                    key=f"channel_{channel.number}_{key}",
                    translation_key=key,
                    pin=pin,
                    convert=convert,
                    channel=channel,
                    **kwargs,
                )
            )

    def add_setup(channel: Channel, types: dict[int, str]) -> None:
        for key, pin, names in (
            ("mode", channel.mode_pin, MODES),
            ("control", channel.control_pin, CONTROLS),
            ("output_type", channel.type_pin, types),
        ):
            add(key, pin, names.get, channel, device_class=SensorDeviceClass.ENUM,
                options=list(names.values()), entity_category=EntityCategory.DIAGNOSTIC)

    def add_alarms(channel: Channel) -> None:
        for key, pin in (("low_alarm", channel.low_alarm_pin), ("high_alarm", channel.high_alarm_pin)):
            add(key, pin, number, channel, device_class=SensorDeviceClass.TEMPERATURE,
                native_unit_of_measurement=unit, suggested_display_precision=1,
                entity_category=EntityCategory.DIAGNOSTIC)

    for channel in HEAT_CHANNELS:
        if not channel.in_use(pins):
            continue
        add("temperature", channel.temperature_pin, number, channel, **temperature)
        add("setpoint", channel.setpoint_pin, setpoint, channel, **temperature)
        add("power", channel.power_pin, number, channel, state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0)
        add_alarms(channel)
        add_setup(channel, HEAT_TYPES)

    if SWITCHED_CHANNEL.in_use(pins):
        if model != "connected_pro":  # The Pro has a humidity sensor here.
            add("temperature", SWITCHED_TEMPERATURE_PIN, number, SWITCHED_CHANNEL, **temperature)
            add_alarms(SWITCHED_CHANNEL)
        add_setup(SWITCHED_CHANNEL, SWITCHED_TYPES)
        add("on_time", SWITCHED_CHANNEL.period_time_pin(0), _time_text, SWITCHED_CHANNEL,
            only_in_modes=(MODE_DAY_NIGHT, MODE_PERIODIC), entity_category=EntityCategory.DIAGNOSTIC)
        add("off_time", SWITCHED_CHANNEL.period_time_pin(1), _time_text, SWITCHED_CHANNEL,
            only_in_modes=(MODE_DAY_NIGHT, MODE_PERIODIC), entity_category=EntityCategory.DIAGNOSTIC)
        for key, pin, time_unit in (
            ("periodic_interval", PERIODIC_INTERVAL_PIN, UnitOfTime.MINUTES),
            ("periodic_duration", PERIODIC_DURATION_PIN, UnitOfTime.SECONDS),
        ):
            add(key, pin, number, SWITCHED_CHANNEL, only_in_modes=(MODE_PERIODIC,),
                device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=time_unit,
                suggested_display_precision=0, entity_category=EntityCategory.DIAGNOSTIC)
    return found


class EvoSensor(EvoEntity, SensorEntity):
    _unrecorded_attributes = frozenset(
        {"channel", "schedule", "ramp", "schedule_unit", "editable", "read_only_reason"}
    )
    entity_description: EvoSensorDescription

    def __init__(self, coordinator: EvoCoordinator, description: EvoSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_placeholders = {"channel": description.channel.name(coordinator.data.pins)}

    @property
    def native_value(self) -> float | str | None:
        description, pins = self.entity_description, self.coordinator.data.pins
        if description.only_in_modes and pins.get(description.channel.mode_pin) not in description.only_in_modes:
            return None
        return description.convert(pins.get(description.pin))

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The channel's schedule, for the schedule card."""
        channel = self.entity_description.channel
        if self.entity_description.translation_key != "setpoint":
            return None
        data = self.coordinator.data
        return schedule_attributes(channel, data.pins, data.online)


class LastReportedSensor(EvoEntity, RestoreSensor):
    """When the thermostat last sent anything, to the minute.

    Blynk keeps the last value of every pin, so the other entities still look
    normal after the thermostat stops. Its clock pins stop moving.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "last_reported"

    def __init__(self, coordinator: EvoCoordinator) -> None:
        super().__init__(coordinator, "last_reported")
        self._restored: datetime | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        data = await self.async_get_last_sensor_data()
        if data and isinstance(data.native_value, datetime):
            self._restored = data.native_value

    @property
    def native_value(self) -> datetime | None:
        reported = self.coordinator.last_reported or self._restored
        return reported.replace(second=0, microsecond=0) if reported else None


class RawPinSensor(EvoEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_translation_key = "raw_pin"

    def __init__(self, coordinator: EvoCoordinator, pin: str) -> None:
        super().__init__(coordinator, f"pin_{pin}")
        self._pin = pin
        self._attr_translation_placeholders = {"pin": pin}

    @property
    def available(self) -> bool:
        return super().available and self._pin in self.coordinator.data.pins

    @property
    def native_value(self) -> str | None:
        value = self.coordinator.data.pins.get(self._pin)
        if value is None:
            return None
        text = value if isinstance(value, str) else json.dumps(value)
        return text.replace("\0", "|")[:MAX_LENGTH_STATE_STATE]


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(EvoSensor(coordinator, d) for d in _descriptions(coordinator.data.pins, entry.data[CONF_MODEL]))
    if all(pin in coordinator.data.pins for pin in CLOCK_PINS):
        async_add_entities([LastReportedSensor(coordinator)])
    known: set[str] = set()

    @callback
    def add_new_pins() -> None:
        # Blynk leaves out pins that have never had a value, so new ones can appear.
        new = coordinator.data.pins.keys() - known
        if new:
            known.update(new)
            async_add_entities(RawPinSensor(coordinator, pin) for pin in sorted(new))

    add_new_pins()
    entry.async_on_unload(coordinator.async_add_listener(add_new_pins))
