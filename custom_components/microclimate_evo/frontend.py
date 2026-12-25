"""Serves the schedule card, so it needs no separate install."""
from __future__ import annotations

from pathlib import Path

from aiohttp import web

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

CARD_PATH = Path(__file__).parent / "www" / "evo-schedule-card.js"


class CardView(HomeAssistantView):
    """The card's script.

    When Home Assistant is slow to answer, the browser shows a page it saved earlier, which can
    be from before an update. So the address must not change with the version, or that page would
    ask for the old card. The browser never saves /api/ addresses for that purpose, and no-cache
    makes it check for a newer file each time.
    """

    url = f"/api/{DOMAIN}/{CARD_PATH.name}"
    name = f"api:{DOMAIN}:card"
    requires_auth = False  # a script tag can't send a token

    async def get(self, request: web.Request) -> web.FileResponse:
        """Send the script, or 304 if the browser's copy is current."""
        return web.FileResponse(CARD_PATH, headers={"Cache-Control": "no-cache"})


async def async_register_card(hass: HomeAssistant) -> None:
    """Load the card on every dashboard."""
    hass.http.register_view(CardView)
    add_extra_js_url(hass, CardView.url)
