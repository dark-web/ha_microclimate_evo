"""Connection state and switched channel state."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity
from .pins import SWITCHED_CHANNEL, SWITCHED_OUTPUT_PIN, number


class OnlineSensor(EvoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "online"

    def __init__(self, coordinator: EvoCoordinator) -> None:
        super().__init__(coordinator, "online")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.online


class SwitchedChannelSensor(EvoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_translation_key = "switched_channel"

    def __init__(self, coordinator: EvoCoordinator) -> None:
        super().__init__(coordinator, "channel_3_state")
        self._attr_translation_placeholders = {"channel": SWITCHED_CHANNEL.name(coordinator.data.pins)}

    @property
    def is_on(self) -> bool | None:
        level = number(self.coordinator.data.pins.get(SWITCHED_OUTPUT_PIN))
        return None if level is None else level > 0


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [OnlineSensor(coordinator)]
    if SWITCHED_OUTPUT_PIN in coordinator.data.pins:
        entities.append(SwitchedChannelSensor(coordinator))
    async_add_entities(entities)
