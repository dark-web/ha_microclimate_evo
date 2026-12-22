"""Polls one Evo thermostat."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EvoAuthError, EvoClient, EvoError
from .const import DOMAIN, READ_BACK_DELAY, READ_BACK_TRIES, SCAN_INTERVAL
from .pins import HeatChannel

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
        self._write_lock = asyncio.Lock()

    async def async_set_setpoint(self, channel: HeatChannel, index: int, value: float) -> None:
        """Write one schedule setpoint, then read it back from the cloud.

        This shows that the cloud holds the value. It does not prove that the
        thermostat has applied it.
        """
        pin = channel.period_value_pin(index)
        async with self._write_lock:
            try:
                data = await self._async_read()
                if not data.online:
                    raise HomeAssistantError("The thermostat is offline, so nothing was changed")
                if not channel.plain_heating_schedule(data.pins):
                    raise HomeAssistantError(
                        "Setpoints can only be changed while the channel is heating in Multi mode, so nothing was changed"
                    )
                if data.pins.get(pin) != value:
                    await self.client.async_set_pin(pin, value)
                    for _ in range(READ_BACK_TRIES):
                        data = await self._async_read()
                        if data.pins.get(pin) == value:
                            break
                        await asyncio.sleep(READ_BACK_DELAY)
                    else:
                        raise HomeAssistantError("The cloud did not keep the new value")
            except EvoError as err:
                raise HomeAssistantError(str(err)) from err
            self.async_set_updated_data(data)

    async def _async_read(self) -> EvoData:
        online, pins = await asyncio.gather(self.client.async_is_online(), self.client.async_get_all())
        return EvoData(online=online, pins=pins)

    async def _async_update_data(self) -> EvoData:
        try:
            return await self._async_read()
        except EvoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EvoError as err:
            raise UpdateFailed(str(err)) from err
