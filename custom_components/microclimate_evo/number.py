"""Schedule setpoints (8 per heating channel) and ramp time, writable."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import EntityCategory, Platform, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, RAMP_MAX, SETPOINT_MAX, SETPOINT_MIN, SETPOINT_STEP
from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity
from .pins import HEAT_CHANNELS, PERIODS, HeatChannel, clock_time, is_celsius, number


class PeriodSetpoint(EvoEntity, NumberEntity):
    """The temperature the channel reaches at the period's time.

    The thermostat starts to ramp before that time and arrives at it.
    """

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.BOX
    _attr_native_max_value = SETPOINT_MAX
    _attr_native_min_value = SETPOINT_MIN
    _attr_native_step = SETPOINT_STEP
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_translation_key = "period_setpoint"

    def __init__(self, coordinator: EvoCoordinator, channel: HeatChannel, index: int) -> None:
        super().__init__(coordinator, f"channel_{channel.number}_period_{index + 1}_setpoint")
        self._channel = channel
        self._index = index
        self._pin = channel.period_value_pin(index)
        self._time_pin = channel.period_time_pin(index)
        self._attr_translation_placeholders = {
            "channel": channel.name(coordinator.data.pins),
            "period": str(index + 1),
        }

    @property
    def available(self) -> bool:
        return super().available and self._channel.takes_setpoints(self.coordinator.data.pins)

    @property
    def native_value(self) -> float | None:
        return number(self.coordinator.data.pins.get(self._pin))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        at = clock_time(self.coordinator.data.pins.get(self._time_pin))
        return {"time": at.isoformat("minutes") if at else None}

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_setpoint(self._channel, self._index, value)


class RampTime(EvoEntity, NumberEntity):
    """How long before a period's time the channel starts to change temperature."""

    _attr_device_class = NumberDeviceClass.DURATION
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_max_value = RAMP_MAX
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_translation_key = "ramp"

    def __init__(self, coordinator: EvoCoordinator, channel: HeatChannel) -> None:
        super().__init__(coordinator, f"channel_{channel.number}_ramp")
        self._channel = channel
        self._attr_translation_placeholders = {"channel": channel.name(coordinator.data.pins)}

    @property
    def available(self) -> bool:
        return super().available and self._channel.takes_setpoints(self.coordinator.data.pins)

    @property
    def native_value(self) -> float | None:
        return number(self.coordinator.data.pins.get(self._channel.ramp_pin))

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_ramp(self._channel, round(value))


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    pins = coordinator.data.pins
    channels = [channel for channel in HEAT_CHANNELS if channel.in_use(pins)]
    registry = er.async_get(hass)
    for channel in channels:
        # The ramp time was a read-only sensor in earlier versions.
        if old := registry.async_get_entity_id(Platform.SENSOR, DOMAIN, f"{entry.entry_id}_channel_{channel.number}_ramp"):
            registry.async_remove(old)
    async_add_entities(RampTime(coordinator, channel) for channel in channels)
    if not is_celsius(pins):
        return  # The limits above are in °C, and no °F thermostat has been seen.
    async_add_entities(
        PeriodSetpoint(coordinator, channel, index)
        for channel in channels
        for index in range(PERIODS)
    )
