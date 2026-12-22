"""Readings and schedule settings, plus raw pin values (disabled by default)."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import time
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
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
    HEAT_CHANNELS,
    MODES,
    PROBE_3_PIN,
    SWITCHED_CHANNEL,
    Channel,
    clock_time,
    is_celsius,
    number,
    setpoint,
)


@dataclass(frozen=True, kw_only=True)
class EvoSensorDescription(SensorEntityDescription):
    pin: str
    convert: Callable[[Any], float | str | None]
    channel: Channel | None = None


def _mode(value: Any) -> str | None:
    return MODES.get(value)


def _time_text(value: Any) -> str | None:
    parsed: time | None = clock_time(value)
    return parsed.isoformat("minutes") if parsed else None


def _descriptions(pins: dict[str, Any]) -> list[EvoSensorDescription]:
    unit = UnitOfTemperature.CELSIUS if is_celsius(pins) else UnitOfTemperature.FAHRENHEIT
    temperature: dict[str, Any] = {
        "device_class": SensorDeviceClass.TEMPERATURE,
        "state_class": SensorStateClass.MEASUREMENT,
        "native_unit_of_measurement": unit,
        "suggested_display_precision": 1,
    }
    found: list[EvoSensorDescription] = []

    def add(key: str, pin: str, convert: Callable[[Any], Any], channel: Channel | None = None, **kwargs: Any) -> None:
        if pin in pins:
            found.append(
                EvoSensorDescription(
                    key=f"channel_{channel.number}_{key}" if channel else key,
                    translation_key=key,
                    pin=pin,
                    convert=convert,
                    channel=channel,
                    **kwargs,
                )
            )

    def add_mode(channel: Channel) -> None:
        add("mode", channel.mode_pin, _mode, channel, device_class=SensorDeviceClass.ENUM,
            options=list(MODES.values()), entity_category=EntityCategory.DIAGNOSTIC)

    for channel in HEAT_CHANNELS:
        if not channel.in_use(pins):
            continue
        add("temperature", channel.temperature_pin, number, channel, **temperature)
        add("setpoint", channel.setpoint_pin, setpoint, channel, **temperature)
        add("power", channel.power_pin, number, channel, state_class=SensorStateClass.MEASUREMENT,
            native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0)
        add("ramp", channel.ramp_pin, number, channel, device_class=SensorDeviceClass.DURATION,
            native_unit_of_measurement=UnitOfTime.MINUTES, suggested_display_precision=0,
            entity_category=EntityCategory.DIAGNOSTIC)
        add_mode(channel)

    add("probe_3", PROBE_3_PIN, number, **temperature)
    if SWITCHED_CHANNEL.in_use(pins):
        add_mode(SWITCHED_CHANNEL)
        # In day and night mode the first two times are the on and off times.
        add("on_time", SWITCHED_CHANNEL.period_time_pin(0), _time_text, SWITCHED_CHANNEL,
            entity_category=EntityCategory.DIAGNOSTIC)
        add("off_time", SWITCHED_CHANNEL.period_time_pin(1), _time_text, SWITCHED_CHANNEL,
            entity_category=EntityCategory.DIAGNOSTIC)
    return found


class EvoSensor(EvoEntity, SensorEntity):
    entity_description: EvoSensorDescription

    def __init__(self, coordinator: EvoCoordinator, description: EvoSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        if description.channel:
            self._attr_translation_placeholders = {"channel": description.channel.name(coordinator.data.pins)}

    @property
    def native_value(self) -> float | str | None:
        return self.entity_description.convert(self.coordinator.data.pins.get(self.entity_description.pin))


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
    async_add_entities(EvoSensor(coordinator, d) for d in _descriptions(coordinator.data.pins))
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
