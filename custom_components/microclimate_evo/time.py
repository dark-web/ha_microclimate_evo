"""Schedule period times: 8 per heating channel, writable."""
from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity
from .pins import HEAT_CHANNELS, PERIODS, HeatChannel, clock_time


class PeriodTime(EvoEntity, TimeEntity):
    """The time at which the channel reaches the period's setpoint."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "period_time"

    def __init__(self, coordinator: EvoCoordinator, channel: HeatChannel, index: int) -> None:
        super().__init__(coordinator, f"channel_{channel.number}_period_{index + 1}_time")
        self._channel = channel
        self._index = index
        self._pin = channel.period_time_pin(index)
        self._attr_translation_placeholders = {
            "channel": channel.name(coordinator.data.pins),
            "period": str(index + 1),
        }

    @property
    def available(self) -> bool:
        return super().available and self._channel.takes_setpoints(self.coordinator.data.pins)

    @property
    def native_value(self) -> time | None:
        return clock_time(self.coordinator.data.pins.get(self._pin))

    async def async_set_value(self, value: time) -> None:
        await self.coordinator.async_set_period_time(self._channel, self._index, value.replace(second=0, microsecond=0))


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        PeriodTime(coordinator, channel, index)
        for channel in HEAT_CHANNELS
        if channel.in_use(coordinator.data.pins)
        for index in range(PERIODS)
    )
