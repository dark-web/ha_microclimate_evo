"""What the Blynk pins mean.

Worked out from readings of an Evo Connected, Connected 2 and Connected 3,
checked against the setpoints and light changes the thermostats made. Only
pins whose meaning was checked that way are listed. The rest stay available as
raw sensors.

Each channel has a block of 30 pins laid out the same way: v30 for channel 1,
v60 for channel 2 and v90 for channel 3, which only switches on and off. The Connected 2 has channels 1 and 3.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any

PERIODS = 8
MODES = {0: "constant", 1: "day_night", 2: "multi"}


@dataclass(frozen=True)
class Channel:
    number: int
    name_pin: str
    base: int

    def period_time_pin(self, index: int) -> str:
        return f"v{self.base + 2 + 2 * index}"

    def period_value_pin(self, index: int) -> str:
        return f"v{self.base + 3 + 2 * index}"

    @property
    def ramp_pin(self) -> str:
        return f"v{self.base + 18}"

    @property
    def mode_pin(self) -> str:
        return f"v{self.base + 23}"

    def name(self, pins: dict[str, Any]) -> str:
        name = pins.get(self.name_pin)
        return name.strip() if isinstance(name, str) and name.strip() else f"Channel {self.number}"

    def in_use(self, pins: dict[str, Any]) -> bool:
        """A channel the model lacks has no schedule times, though its other pins may read 0."""
        return self.period_time_pin(0) in pins


@dataclass(frozen=True)
class HeatChannel(Channel):
    temperature_pin: str
    power_pin: str
    setpoint_pin: str


HEAT_CHANNELS = (
    HeatChannel(1, "v16", 30, "v0", "v4", "v8"),
    HeatChannel(2, "v17", 60, "v1", "v5", "v9"),
)
SWITCHED_CHANNEL = Channel(3, "v18", 90)
SWITCHED_STATE_PIN = "v10"
PROBE_3_PIN = "v2"
UNIT_PINS = ("v8", "v9")


def number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def setpoint(value: Any) -> float | None:
    """Parse a live setpoint such as "25.4C"."""
    if not isinstance(value, str):
        return None
    try:
        return float(value.strip().rstrip("CF"))
    except ValueError:
        return None


def clock_time(value: Any) -> time | None:
    """Parse a time: seconds after midnight, then NUL-separated extras."""
    if not isinstance(value, str):
        return None
    try:
        seconds = int(value.split("\0")[0])
        return time(seconds // 3600, seconds % 3600 // 60, seconds % 60)
    except ValueError:
        return None


def is_celsius(pins: dict[str, Any]) -> bool:
    return not any(str(pins.get(pin, "")).strip().endswith("F") for pin in UNIT_PINS)
