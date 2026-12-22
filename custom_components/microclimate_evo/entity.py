"""Base entity for Microclimate Evo."""
from __future__ import annotations

from homeassistant.const import CONF_MODEL
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MODELS
from .coordinator import EvoCoordinator


class EvoEntity(CoordinatorEntity[EvoCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: EvoCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Microclimate",
            model=MODELS[entry.data[CONF_MODEL]],
        )
