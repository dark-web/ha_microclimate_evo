"""Polls one Evo thermostat."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EvoAuthError, EvoClient, EvoError
from .const import DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

type EvoConfigEntry = ConfigEntry[EvoCoordinator]


@dataclass(frozen=True)
class EvoData:
    """One reading of the thermostat."""

    online: bool
    pins: dict[str, Any]


class EvoCoordinator(DataUpdateCoordinator[EvoData]):
    config_entry: EvoConfigEntry

    def __init__(self, hass: HomeAssistant, entry: EvoConfigEntry, client: EvoClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL)
        self.client = client

    async def _async_update_data(self) -> EvoData:
        try:
            online, pins = await asyncio.gather(
                self.client.async_is_online(), self.client.async_get_all()
            )
        except EvoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EvoError as err:
            raise UpdateFailed(str(err)) from err
        return EvoData(online=online, pins=pins)
