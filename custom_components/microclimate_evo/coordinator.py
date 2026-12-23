"""Polls one Evo thermostat."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from itertools import pairwise
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import EvoAuthError, EvoClient, EvoError
from .const import CONF_POLL_INTERVAL, DOMAIN, POLL_INTERVAL_DEFAULT, READ_BACK_DELAY, READ_BACK_TRIES, SETPOINT_STEP
from .pins import (
    CLOCK_PINS,
    PERIODS,
    SWITCH_OFF,
    SWITCH_ON,
    SWITCH_PIN,
    HeatChannel,
    can_switch,
    clock_time,
    switched_on,
    with_clock_time,
)

_LOGGER = logging.getLogger(__name__)

type EvoConfigEntry = ConfigEntry[EvoCoordinator]


@dataclass(frozen=True)
class EvoData:
    """One reading of the thermostat."""

    online: bool
    pins: dict[str, Any]


def _check_can_write(data: EvoData) -> None:
    if not data.online:
        raise HomeAssistantError("The thermostat is offline")


def _check_schedule_in_use(channel: HeatChannel, pins: dict[str, Any]) -> None:
    if not channel.takes_setpoints(pins):
        raise HomeAssistantError(
            "The schedule can only be changed in Multi mode with heating or cooling control"
        )


class EvoCoordinator(DataUpdateCoordinator[EvoData]):
    config_entry: EvoConfigEntry

    def __init__(self, hass: HomeAssistant, entry: EvoConfigEntry, client: EvoClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=entry.options.get(CONF_POLL_INTERVAL, POLL_INTERVAL_DEFAULT)),
        )
        self.client = client
        # When the thermostat's clock was last seen to move. None until it has.
        self.last_reported: datetime | None = None
        self._clock: list[Any] | None = None
        self._write_lock = asyncio.Lock()
        self._last_read: EvoData | None = None
        self._write_sent = False

    async def async_set_setpoint(self, channel: HeatChannel, index: int, value: float) -> None:
        """Write one schedule setpoint."""
        async with self._writing():
            await self._async_write_setpoint(channel, index, value)

    async def async_set_ramp(self, channel: HeatChannel, minutes: int) -> None:
        """Write the ramp time."""
        async with self._writing():
            await self._async_write_ramp(channel, minutes)

    async def async_set_period_time(self, channel: HeatChannel, index: int, value: time) -> None:
        """Write the time of one schedule period."""
        async with self._writing():
            await self._async_write_period_time(channel, index, value)

    async def async_set_schedule(
        self, channel: HeatChannel, periods: list[tuple[time, float]], ramp: int | None = None
    ) -> None:
        """Write all periods of a channel, and the ramp time if given.

        Each value is a separate request, so a failure can leave the schedule
        part-changed. The order of the writes keeps the times ascending throughout.
        """
        async with self._writing():
            data = await self._async_read()
            pins = data.pins
            _check_can_write(data)
            _check_schedule_in_use(channel, pins)
            old = [clock_time(pins.get(channel.period_time_pin(i))) for i in range(PERIODS)]
            if None in old or any(a >= b for a, b in pairwise(old)):
                raise HomeAssistantError("The thermostat's own times are not in order. Correct them in the app first")
            if any(with_clock_time(pins.get(channel.period_time_pin(i)), time()) is None for i in range(PERIODS)):
                raise HomeAssistantError("A period's time is in an unknown format")
            new = [at for at, _ in periods]
            order = [i for i in range(PERIODS) if new[i] <= old[i]]
            order += [i for i in reversed(range(PERIODS)) if new[i] > old[i]]
            try:
                for index in order:
                    at, value = periods[index]
                    await self._async_write_period_time(channel, index, at)
                    await self._async_write_setpoint(channel, index, value)
                if ramp is not None:
                    await self._async_write_ramp(channel, ramp)
            except (EvoError, HomeAssistantError) as err:
                if self._write_sent:
                    raise HomeAssistantError(f"The schedule may be part-changed, so check it. {err}") from err
                raise

    async def async_switch_channel(self, on: bool) -> None:
        """Switch the on/off channel."""

        def new_value(pins: dict[str, Any]) -> int:
            if not can_switch(pins):
                raise HomeAssistantError(
                    "The channel can only be switched in constant or day and night mode with fixed control"
                )
            return SWITCH_ON if on else SWITCH_OFF

        async with self._writing():
            await self._async_write(SWITCH_PIN, new_value, applied=lambda pins: switched_on(pins) is on)

    async def _async_write_setpoint(self, channel: HeatChannel, index: int, value: float) -> None:
        value = round(value / SETPOINT_STEP) * SETPOINT_STEP

        def new_value(pins: dict[str, Any]) -> float:
            _check_schedule_in_use(channel, pins)
            return value

        await self._async_write(channel.period_value_pin(index), new_value)

    async def _async_write_ramp(self, channel: HeatChannel, minutes: int) -> None:
        def new_value(pins: dict[str, Any]) -> int:
            _check_schedule_in_use(channel, pins)
            return minutes

        await self._async_write(channel.ramp_pin, new_value)

    async def _async_write_period_time(self, channel: HeatChannel, index: int, value: time) -> None:
        """Write a period's time, keeping the periods in order.

        The thermostat has been seen to sort the periods by time, which would
        give every period a new number.
        """
        pin = channel.period_time_pin(index)

        def new_value(pins: dict[str, Any]) -> str:
            _check_schedule_in_use(channel, pins)
            for neighbour in (index - 1, index + 1):
                if not 0 <= neighbour < PERIODS:
                    continue
                other = clock_time(pins.get(channel.period_time_pin(neighbour)))
                if other is None:
                    raise HomeAssistantError(f"Period {neighbour + 1} has no readable time")
                if not (other < value if neighbour < index else value < other):
                    raise HomeAssistantError(
                        f"Period {index + 1} must be {'after' if neighbour < index else 'before'} "
                        f"period {neighbour + 1} ({other:%H:%M})"
                    )
            new = with_clock_time(pins.get(pin), value)
            if new is None:
                raise HomeAssistantError("The period's time is in an unknown format")
            return new

        await self._async_write(pin, new_value)

    @asynccontextmanager
    async def _writing(self) -> AsyncIterator[None]:
        """Allow one change at a time, and show the last reading when it ends."""
        async with self._write_lock:
            self._last_read = None
            self._write_sent = False
            try:
                yield
            except (EvoError, HomeAssistantError) as err:
                raise HomeAssistantError(str(err) if self._write_sent else f"{err}. Nothing was changed") from err
            finally:
                if self._last_read:
                    self.async_set_updated_data(self._last_read)

    async def _async_write(
        self,
        pin: str,
        new_value: Callable[[dict[str, Any]], float | str],
        applied: Callable[[dict[str, Any]], bool] = lambda pins: True,
    ) -> None:
        """Write one pin, then read it back.

        `new_value` gets the pins as read just before the write. It returns the
        value to write, or raises if the write is not safe. The read-back shows
        that the cloud holds the value. Only `applied` can show that the
        thermostat acted.
        """
        data = await self._async_read()
        _check_can_write(data)
        value = new_value(data.pins)
        if data.pins.get(pin) == value and applied(data.pins):
            return

        self._write_sent = True
        await self.client.async_set_pin(pin, value)
        for _ in range(READ_BACK_TRIES):
            data = await self._async_read()
            if data.pins.get(pin) == value and applied(data.pins):
                return
            await asyncio.sleep(READ_BACK_DELAY)
        if data.pins.get(pin) != value:
            raise HomeAssistantError("The cloud did not keep the new value")
        _LOGGER.warning("The cloud has the new value, but the thermostat has not acted on it yet")

    async def _async_read(self) -> EvoData:
        online, pins = await asyncio.gather(self.client.async_is_online(), self.client.async_get_all())
        clock = [pins.get(pin) for pin in CLOCK_PINS]
        if self._clock is not None and clock != self._clock:
            self.last_reported = dt_util.utcnow()
        self._clock = clock
        self._last_read = EvoData(online=online, pins=pins)
        return self._last_read

    async def _async_update_data(self) -> EvoData:
        try:
            return await self._async_read()
        except EvoAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EvoError as err:
            raise UpdateFailed(str(err)) from err
