"""Diagnostics download: every pin value, without the token."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import EvoConfigEntry


def _strip_token(value: Any, token: str) -> Any:
    if isinstance(value, str):
        return value.replace(token, REDACTED)
    if isinstance(value, list):
        return [_strip_token(item, token) for item in value]
    if isinstance(value, dict):
        return {key: _strip_token(item, token) for key, item in value.items()}
    return value


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: EvoConfigEntry) -> dict[str, Any]:
    data = entry.runtime_data.data
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_TOKEN}),
        "online": data.online,
        "pins": _strip_token(data.pins, entry.data[CONF_TOKEN]),
    }
