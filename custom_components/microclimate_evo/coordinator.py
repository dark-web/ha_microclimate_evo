"""Polls one Evo thermostat."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EvoAuthError, EvoClient, EvoError
from .const import DOMAIN, READ_BACK_DELAY, READ_BACK_TRIES, SCAN_INTERVAL
from .pins import SWITCH_OFF, SWITCH_ON, SWITCH_PIN, HeatChannel, can_switch, switched_on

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
        """Write one schedule setpoint."""
        await self._async_write(
            channel.period_value_pin(index),
            value,
            channel.takes_setpoints,
            "Setpoints can only be changed in Multi mode with heating or cooling control, so nothing was changed",
        )

    async def async_switch_channel(self, on: bool) -> None:
        """Switch the on/off channel."""
        await self._async_write(
            SWITCH_PIN,
            SWITCH_ON if on else SWITCH_OFF,
            can_switch,
            "The channel can only be switched in constant or day and night mode with fixed control, "
            "so nothing was changed",
            applied=lambda pins: switched_on(pins) is on,
        )

    async def _async_write(
        self,
        pin: str,
        value: float,
        allowed: Callable[[dict[str, Any]], bool],
        refusal: str,
        applied: Callable[[dict[str, Any]], bool] = lambda pins: True,
    ) -> None:
        """Write one pin if the channel's settings allow it, then read it back.

        The settings are read just before the write. The read-back shows that the
        cloud holds the value. Only `applied` can show that the thermostat acted.
        """

        def stored(pins: dict[str, Any]) -> bool:
            return pins.get(pin) == value

        async with self._write_lock:
            try:
                data = await self._async_read()
                if not data.online:
                    raise HomeAssistantError("The thermostat is offline, so nothing was changed")
                if not allowed(data.pins):
                    raise HomeAssistantError(refusal)
                if not (stored(data.pins) and applied(data.pins)):
                    await self.client.async_set_pin(pin, value)
                    for _ in range(READ_BACK_TRIES):
                        data = await self._async_read()
                        if stored(data.pins) and applied(data.pins):
                            break
                        await asyncio.sleep(READ_BACK_DELAY)
                    else:
                        if not stored(data.pins):
                            raise HomeAssistantError("The cloud did not keep the new value")
                        _LOGGER.warning("The cloud has the new value, but the thermostat has not acted on it yet")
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
