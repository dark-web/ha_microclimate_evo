"""Switch for the on/off channel."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity
from .pins import SWITCH_PIN, SWITCHED_CHANNEL, can_switch, number


class ChannelSwitch(EvoEntity, SwitchEntity):
    """Shows what the channel is set to. The binary sensor shows the output."""

    _attr_translation_key = "switched_channel"

    def __init__(self, coordinator: EvoCoordinator) -> None:
        super().__init__(coordinator, "channel_3_switch")
        self._attr_translation_placeholders = {"channel": SWITCHED_CHANNEL.name(coordinator.data.pins)}

    @property
    def available(self) -> bool:
        return super().available and can_switch(self.coordinator.data.pins)

    @property
    def is_on(self) -> bool | None:
        level = number(self.coordinator.data.pins.get(SWITCH_PIN))
        return None if level is None else level > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_switch_channel(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_switch_channel(False)


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if SWITCH_PIN in entry.runtime_data.data.pins:
        async_add_entities([ChannelSwitch(entry.runtime_data)])
