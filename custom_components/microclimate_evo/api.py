"""Client for the Blynk HTTPS API that the Evo thermostats report to.

Blynk takes the device token in the query string, so aiohttp errors can carry
it in their text. No aiohttp error is allowed out of this module: each one is
replaced by an EvoError without the URL.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

from .const import BASE_URL, REQUEST_TIMEOUT


class EvoError(Exception):
    """The Blynk cloud could not be reached or gave an unusable answer."""


class EvoAuthError(EvoError):
    """The Blynk cloud does not recognise the token."""


class EvoClient:
    """Reads and writes one Evo thermostat."""

    def __init__(self, session: aiohttp.ClientSession, token: str) -> None:
        self._session = session
        self._token = token

    async def async_get_all(self) -> dict[str, Any]:
        """Return the stored value of every pin, keyed by pin name."""
        data = await self._get("getAll")
        if not isinstance(data, dict):
            raise EvoError("Unexpected answer from the Blynk cloud")
        return data

    async def async_is_online(self) -> bool:
        """Return whether the thermostat is connected to the Blynk cloud."""
        data = await self._get("isHardwareConnected")
        if not isinstance(data, bool):
            raise EvoError("Unexpected answer from the Blynk cloud")
        return data

    async def async_set_pin(self, pin: str, value: float | str) -> None:
        """Store a new value for one pin.

        Blynk returns a value of several parts joined by NUL, and takes it as the
        same parameter repeated once per part.
        """
        await self._get("update", [(pin, part) for part in str(value).split("\0")])

    async def _get(self, endpoint: str, params: list[tuple[str, str]] | None = None) -> Any:
        try:
            async with self._session.get(
                f"{BASE_URL}/{endpoint}",
                params=[("token", self._token), *(params or [])],
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as resp:
                status = resp.status
                body = await resp.text()
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise EvoError(f"Request failed ({type(err).__name__})") from None

        try:
            data = json.loads(body)
        except ValueError:
            data = None

        if status != 200:
            error = data.get("error") if isinstance(data, dict) else None
            message = error.get("message") if isinstance(error, dict) else None
            if status == 401 or (isinstance(message, str) and "invalid token" in message.lower()):
                raise EvoAuthError("Token not recognised")
            raise EvoError(f"The Blynk cloud answered with HTTP {status}")
        return data
