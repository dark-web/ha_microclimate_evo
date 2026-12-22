"""What the Blynk pins mean.

Worked out from readings of an Evo Connected, Connected 2 and Connected 3,
checked against the setpoints and light changes the thermostats made. Only
pins whose meaning was checked that way are listed. The rest stay available as
raw sensors.

What a value means depends on the channel's settings. In fixed control a
heating channel outputs a set percentage with no temperature control, and its
setpoint reads "29.4%" instead of "29.4C", so writing a temperature there would set a heater's power. That is
why setpoints may only be written while takes_setpoints() is true.

Each channel has a block of 30 pins laid out the same way: v30 for channel 1,
v60 for channel 2 and v90 for channel 3, which only switches on and off. The Connected 2 has channels 1 and 3.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from typing import Any

PERIODS = 8

# Read back after changing each setting in the app on a Connected 2.
MODES = {0: "constant", 1: "day_night", 2: "multi", 3: "periodic", 4: "seasonal"}
MODE_CONSTANT = 0
MODE_DAY_NIGHT = 1
MODE_MULTI = 2
MODE_PERIODIC = 3
CONTROLS = {0: "fixed", 1: "heating", 2: "cooling"}
TEMPERATURE_CONTROLS = (1, 2)
# 0 means pulse on a heating channel, which the app does not let you set to on/off.
HEAT_TYPES = {0: "pulse", 1: "dimming"}
SWITCHED_TYPES = {0: "on_off"}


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
    def low_alarm_pin(self) -> str:
        return f"v{self.base + 19}"

    @property
    def high_alarm_pin(self) -> str:
        return f"v{self.base + 20}"

    @property
    def mode_pin(self) -> str:
        return f"v{self.base + 23}"

    @property
    def control_pin(self) -> str:
        return f"v{self.base + 22}"

    @property
    def type_pin(self) -> str:
        return f"v{self.base + 24}"

    def takes_setpoints(self, pins: dict[str, Any]) -> bool:
        """Whether all 8 values are in use and are temperatures."""
        return pins.get(self.mode_pin) == MODE_MULTI and pins.get(self.control_pin) in TEMPERATURE_CONTROLS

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
# The output level. v10 looks like a state but shows the setpoint in heating and cooling.
SWITCHED_OUTPUT_PIN = "v6"
SWITCHED_TEMPERATURE_PIN = "v2"
# Switches the output with the settings can_switch() checks for. In day and night
# mode this is not the state: the times can turn the light on while it reads 0.
SWITCH_PIN = "v93"
SWITCH_ON = 25
SWITCH_OFF = 0
# Periodic timing. The app shows and sets the interval in channel 1's block (v55),
# not in v115 where the layout puts it. Seen on a Connected 2 only, and which of
# the two the thermostat obeys is not known, so do not write either.
PERIODIC_INTERVAL_PIN = "v55"
PERIODIC_DURATION_PIN = "v116"
# The thermostat's own date and clock. The clock can be minutes out, so only use
# them to see that the thermostat is still sending.
CLOCK_PINS = ("v26", "v27")
UNIT_PINS = ("v8", "v9")


def can_switch(pins: dict[str, Any]) -> bool:
    """The setups it was tested in: constant or day and night, fixed, on/off."""
    channel = SWITCHED_CHANNEL
    return pins.get(channel.mode_pin) in (MODE_CONSTANT, MODE_DAY_NIGHT) and all(
        pins.get(pin) == 0 for pin in (channel.control_pin, channel.type_pin)
    )


def switched_on(pins: dict[str, Any]) -> bool | None:
    """Whether the on/off channel's output is on."""
    level = number(pins.get(SWITCHED_OUTPUT_PIN))
    return None if level is None else level > 0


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


def with_clock_time(value: Any, new: time) -> str | None:
    """Put a new time into a period's stored value, which holds it twice, and keep the rest."""
    if clock_time(value) is None:
        return None
    first, second, *rest = [*value.split("\0"), None]
    if first != second:
        return None
    seconds = str(new.hour * 3600 + new.minute * 60)
    return "\0".join([seconds, seconds, *rest[:-1]])


def is_celsius(pins: dict[str, Any]) -> bool:
    return not any(str(pins.get(pin, "")).strip().endswith("F") for pin in UNIT_PINS)
