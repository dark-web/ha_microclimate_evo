"""Serves the schedule card, so it needs no separate install."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN

CARD_PATH = Path(__file__).parent / "www" / "evo-schedule-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_PATH.name}"


async def async_register_card(hass: HomeAssistant) -> None:
    """Load the card on every dashboard."""
    # Browsers cache the file, so its address changes with its content.
    digest = await hass.async_add_executor_job(lambda: sha256(CARD_PATH.read_bytes()).hexdigest()[:12])
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_PATH), True)])
    add_extra_js_url(hass, f"{CARD_URL}?v={digest}")
