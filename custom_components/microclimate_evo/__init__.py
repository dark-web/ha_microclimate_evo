"""Microclimate Evo reptile thermostats, through Microclimate's Blynk cloud."""
from __future__ import annotations

from homeassistant.const import CONF_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import EvoClient
from .const import DOMAIN
from .coordinator import EvoConfigEntry, EvoCoordinator
from .services import async_setup_services

PLATFORMS = [Platform.BINARY_SENSOR, Platform.NUMBER, Platform.SENSOR, Platform.SWITCH, Platform.TIME]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    async_setup_services(hass)
    if "frontend" in hass.config.components:
        from .frontend import async_register_card

        await async_register_card(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EvoConfigEntry) -> bool:
    client = EvoClient(async_get_clientsession(hass), entry.data[CONF_TOKEN])
    coordinator = EvoCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EvoConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
