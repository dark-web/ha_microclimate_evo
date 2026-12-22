"""The set_schedule action."""
from __future__ import annotations

from datetime import time
from itertools import pairwise
from typing import Any

import voluptuous as vol
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, RAMP_MAX, SETPOINT_MAX, SETPOINT_MIN
from .pins import PERIODS, HeatChannel, is_celsius
from .sensor import EvoSensor

SERVICE_SET_SCHEDULE = "set_schedule"


def _whole_minute(value: time) -> time:
    return value.replace(second=0, microsecond=0)


def _in_order(periods: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(first["time"] >= second["time"] for first, second in pairwise(periods)):
        raise vol.Invalid("each period must be later than the one before it")
    return periods


PERIOD_SCHEMA = vol.Schema(
    {
        vol.Required("time"): vol.All(cv.time, _whole_minute),
        vol.Required("temperature"): vol.All(vol.Coerce(float), vol.Range(min=SETPOINT_MIN, max=SETPOINT_MAX)),
    }
)


async def _async_set_schedule(entity: Entity, call: ServiceCall) -> None:
    description = entity.entity_description if isinstance(entity, EvoSensor) else None
    if (
        description is None
        or not isinstance(description.channel, HeatChannel)
        or description.pin != description.channel.setpoint_pin
    ):
        raise ServiceValidationError("Choose the current setpoint sensor of a heating channel")
    if not is_celsius(entity.coordinator.data.pins):
        raise ServiceValidationError("The thermostat is set to °F, which is not supported")
    await entity.coordinator.async_set_schedule(
        description.channel,
        [(period["time"], round(period["temperature"], 1)) for period in call.data["periods"]],
        call.data.get("ramp"),
    )


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        entity_domain=SENSOR_DOMAIN,
        func=_async_set_schedule,
        schema={
            vol.Required("periods"): vol.All([PERIOD_SCHEMA], vol.Length(min=PERIODS, max=PERIODS), _in_order),
            vol.Optional("ramp"): vol.All(vol.Coerce(int), vol.Range(min=0, max=RAMP_MAX)),
        },
    )
