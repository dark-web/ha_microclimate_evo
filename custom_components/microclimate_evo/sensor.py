"""Raw pin values, disabled by default.

They exist to work out what each pin means: enable one, change a setting in
the Microclimate app and watch it move.
"""
from __future__ import annotations

import json

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import MAX_LENGTH_STATE_STATE, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import EvoConfigEntry, EvoCoordinator
from .entity import EvoEntity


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
        return text[:MAX_LENGTH_STATE_STATE]


async def async_setup_entry(
    hass: HomeAssistant, entry: EvoConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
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
