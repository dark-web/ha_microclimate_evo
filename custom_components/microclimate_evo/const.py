"""Constants for Microclimate Evo."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "microclimate_evo"

BASE_URL = "https://microclimate.blynk.cc/external/api"
REQUEST_TIMEOUT = 15
SCAN_INTERVAL = timedelta(seconds=30)

MODELS: dict[str, str] = {
    "connect": "Evo Connect",
    "connected_2": "Evo Connected 2",
    "connected_3": "Evo Connected 3",
    "connected_pro": "Evo Connected Pro",
}
