"""Constants for Microclimate Evo."""
from __future__ import annotations

DOMAIN = "microclimate_evo"

BASE_URL = "https://microclimate.blynk.cc/external/api"
REQUEST_TIMEOUT = 15
CONF_POLL_INTERVAL = "poll_interval"
# Seconds between readings. A reading is two requests, which count towards
# the message quota of the Blynk account Microclimate pays for.
POLL_INTERVAL_DEFAULT = 30
POLL_INTERVAL_MIN = 15
POLL_INTERVAL_MAX = 300
READ_BACK_TRIES = 5
READ_BACK_DELAY = 1

# Limits for a schedule setpoint. The thermostat itself accepts 0 to 100 °C.
SETPOINT_MIN = 5.0
SETPOINT_MAX = 40.0
# The thermostat works in half degrees. What it does with a value in between is not known.
SETPOINT_STEP = 0.5
# Limit for the ramp time in minutes. The thermostat's own range is not known.
# 180 is the gap between 8 evenly spaced periods.
RAMP_MAX = 180

MODELS: dict[str, str] = {
    "connect": "Evo Connect",
    "connected_2": "Evo Connected 2",
    "connected_3": "Evo Connected 3",
    "connected_pro": "Evo Connected Pro",
}
