"""A heating channel's schedule in the form the schedule card reads."""
from __future__ import annotations

from typing import Any

from .pins import CONTROLS, MODE_MULTI, PERIODS, TEMPERATURE_CONTROLS, HeatChannel, clock_time, is_celsius, number


def schedule_attributes(channel: HeatChannel, pins: dict[str, Any], online: bool) -> dict[str, Any]:
    times = [clock_time(pins.get(channel.period_time_pin(i))) for i in range(PERIODS)]
    ramp = number(pins.get(channel.ramp_pin))
    if CONTROLS.get(pins.get(channel.control_pin)) == "fixed":
        unit = "%"
    else:
        unit = "°C" if is_celsius(pins) else "°F"

    reason = None
    if not online:
        reason = "offline"
    elif not is_celsius(pins):
        reason = "unit"
    elif pins.get(channel.mode_pin) != MODE_MULTI:
        reason = "mode"
    elif pins.get(channel.control_pin) not in TEMPERATURE_CONTROLS:
        reason = "control"
    elif None in times or any(a >= b for a, b in zip(times, times[1:])):
        reason = "order"

    return {
        "channel": channel.number,
        "schedule": [
            {
                "time": at.isoformat("minutes") if at else None,
                "temperature": number(pins.get(channel.period_value_pin(i))),
            }
            for i, at in enumerate(times)
        ],
        "ramp": None if ramp is None else int(ramp),
        "schedule_unit": unit,
        "editable": reason is None,
        "read_only_reason": reason,
    }
