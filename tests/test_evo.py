"""Tests against a mocked Blynk cloud."""
import asyncio
import json
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
import voluptuous as vol
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, State
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
    mock_restore_cache_with_extra_data,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.microclimate_evo.config_flow import _unique_id
from custom_components.microclimate_evo.const import BASE_URL, DOMAIN
from custom_components.microclimate_evo.diagnostics import async_get_config_entry_diagnostics

TOKEN = "secret-token-1"
PINS = {"v1": 21.5, "v2": 20, "v3": [1, 2], "v124": f"x{TOKEN}x"}
INVALID = {"error": {"message": "Invalid token."}}
USER_INPUT = {"name": "Rex", "model": "connected_2", "token": f" {TOKEN} "}


def mock_cloud(aioclient_mock, pins=PINS, online="true"):
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{BASE_URL}/getAll", json=pins)
    aioclient_mock.get(f"{BASE_URL}/isHardwareConnected", text=online)


async def add_entry(hass, token=TOKEN):
    entry = MockConfigEntry(
        domain=DOMAIN, title="Rex", unique_id=_unique_id(token), data={"model": "connected_2", "token": token}
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_user_flow(hass, aioclient_mock):
    mock_cloud(aioclient_mock)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Rex"
    assert result["data"] == {"model": "connected_2", "token": TOKEN}
    assert TOKEN not in result["result"].unique_id

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT)
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("response", "errors"),
    [
        ({"status": 400, "json": INVALID}, {"token": "invalid_auth"}),
        ({"status": 500}, {"base": "cannot_connect"}),
        ({"text": "<html>"}, {"base": "cannot_connect"}),
        ({"exc": aiohttp.ClientError(f"boom token={TOKEN}")}, {"base": "cannot_connect"}),
        ({"exc": TimeoutError()}, {"base": "cannot_connect"}),
    ],
)
async def test_user_flow_errors(hass, aioclient_mock, response, errors):
    aioclient_mock.get(f"{BASE_URL}/getAll", **response)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors


async def test_entities_and_new_pins(hass, aioclient_mock):
    mock_cloud(aioclient_mock)
    entry = await add_entry(hass)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert (device.name, device.model) == ("Rex", "Evo Connected 2")
    assert hass.states.get("binary_sensor.rex_cloud_connection").state == "on"

    registry = er.async_get(hass)
    assert registry.async_get("sensor.rex_raw_v1").disabled
    registry.async_update_entity("sensor.rex_raw_v1", disabled_by=None)
    registry.async_update_entity("sensor.rex_raw_v3", disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.rex_raw_v1").state == "21.5"
    assert hass.states.get("sensor.rex_raw_v3").state == "[1, 2]"

    mock_cloud(aioclient_mock, pins={"v3": [1], "v9": 5}, online="false")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=60))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("binary_sensor.rex_cloud_connection").state == "off"
    assert hass.states.get("sensor.rex_raw_v1").state == "unavailable"
    assert registry.async_get("sensor.rex_raw_v9")


async def test_token_never_logged_or_in_diagnostics(hass, aioclient_mock, caplog):
    mock_cloud(aioclient_mock)
    entry = await add_entry(hass)
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["pins"]["v1"] == 21.5
    assert TOKEN not in str(diagnostics)

    aioclient_mock.clear_requests()
    error = aiohttp.ClientError(f"boom token={TOKEN}")
    aioclient_mock.get(f"{BASE_URL}/getAll", exc=error)
    aioclient_mock.get(f"{BASE_URL}/isHardwareConnected", exc=error)
    await entry.runtime_data.async_refresh()
    assert hass.states.get("binary_sensor.rex_cloud_connection").state == "unavailable"
    assert "Request failed (ClientError)" in caplog.text
    ours = [r for r in caplog.records if r.name.startswith("custom_components")]
    assert ours and all(TOKEN not in caplog.handler.format(r) for r in ours)


async def test_reauth(hass, aioclient_mock):
    aioclient_mock.get(f"{BASE_URL}/getAll", status=400, json=INVALID)
    aioclient_mock.get(f"{BASE_URL}/isHardwareConnected", status=400, json=INVALID)
    entry = await add_entry(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flow = hass.config_entries.flow.async_progress()[0]
    assert flow["context"]["source"] == SOURCE_REAUTH

    mock_cloud(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"token": "new-token"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data == {"model": "connected_2", "token": "new-token"}
    assert entry.unique_id == _unique_id("new-token")
    assert entry.state is ConfigEntryState.LOADED


async def test_only_reads_without_a_service_call(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    assert {call[1].path.rsplit("/", 1)[1] for call in aioclient_mock.mock_calls} == {"getAll", "isHardwareConnected"}


def fixture(model):
    return json.loads((Path(__file__).parent / "fixtures" / f"{model}.json").read_text())


def number_states(hass):
    return sorted(s.entity_id for s in hass.states.async_all("number") if s.entity_id.endswith("_setpoint"))


async def test_two_heating_channels(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    state = lambda entity: hass.states.get(entity).state
    assert float(state("sensor.rex_lamp_a_temperature")) == pytest.approx(25.32, abs=0.01)
    assert state("sensor.rex_lamp_a_current_setpoint") == "25.4"
    assert state("sensor.rex_lamp_b_current_setpoint") == "26.3"
    assert float(state("sensor.rex_lamp_b_power")) == pytest.approx(32.94, abs=0.01)
    assert float(state("sensor.rex_light_temperature")) == pytest.approx(23.96, abs=0.01)
    assert float(state("number.rex_lamp_a_ramp_time")) == 120
    assert state("sensor.rex_lamp_a_mode") == "multi"
    assert (state("sensor.rex_lamp_b_control"), state("sensor.rex_lamp_b_output_type")) == ("heating", "dimming")
    assert (state("sensor.rex_light_control"), state("sensor.rex_light_output_type")) == ("fixed", "on_off")
    alarms = [float(state(f"sensor.rex_lamp_{c}_{a}_alarm")) for c in "ab" for a in ("low", "high")]
    assert alarms == [14, 38, 17, 35]
    assert float(state("sensor.rex_light_high_alarm")) == 32
    assert state("binary_sensor.rex_light") == "on"
    assert state("sensor.rex_light_mode") == "day_night"
    assert (state("sensor.rex_light_on_time"), state("sensor.rex_light_off_time")) == ("06:39", "17:43")
    assert len(number_states(hass)) == 16
    period_4 = hass.states.get("number.rex_lamp_b_period_4_setpoint")
    assert (period_4.state, period_4.attributes["time"]) == ("26.0", "09:00")


async def test_one_heating_channel(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connect"))
    await add_entry(hass)
    assert len(number_states(hass)) == 8
    assert hass.states.get("sensor.rex_light_temperature") is None


async def test_two_channel_model_with_irregular_times(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_2"))
    await add_entry(hass)
    assert number_states(hass) == [f"number.rex_lamp_a_period_{i}_setpoint" for i in range(1, 9)]
    times = [hass.states.get(e).attributes["time"] for e in number_states(hass)]
    assert times == ["03:00", "07:00", "12:00", "16:00", "18:00", "20:00", "22:00", "23:59"]


async def set_setpoint(hass, value):
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.rex_lamp_b_period_4_setpoint", "value": value},
        blocking=True,
    )


def updates(aioclient_mock):
    return [dict(c[1].query) for c in aioclient_mock.mock_calls if c[1].path.endswith("/update")]


async def test_write_setpoint(hass, aioclient_mock):
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    await add_entry(hass)

    await set_setpoint(hass, 26.0)
    assert updates(aioclient_mock) == []  # unchanged value is not sent

    async def store(method, url, data):
        aioclient_mock.clear_requests()
        mock_cloud(aioclient_mock, {**pins, "v69": 26.5})
        return AiohttpClientMockResponse(method, url, text="")

    aioclient_mock.get(f"{BASE_URL}/update", side_effect=store)
    sent = []
    client = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.client
    original = client.async_set_pin

    async def record(pin, value):
        sent.append((pin, value))
        await original(pin, value)

    client.async_set_pin = record
    await set_setpoint(hass, 26.5)
    assert sent == [("v69", 26.5)]
    assert hass.states.get("number.rex_lamp_b_period_4_setpoint").state == "26.5"


async def test_write_failures(hass, aioclient_mock, monkeypatch):
    monkeypatch.setattr("custom_components.microclimate_evo.coordinator.READ_BACK_DELAY", 0)
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    await add_entry(hass)
    with pytest.raises(ServiceValidationError):
        await set_setpoint(hass, 41)

    aioclient_mock.get(f"{BASE_URL}/update", text="")
    with pytest.raises(HomeAssistantError, match="did not keep"):
        await set_setpoint(hass, 26.5)
    assert updates(aioclient_mock) == [{"token": TOKEN, "v69": "26.5"}]

    mock_cloud(aioclient_mock, pins, online="false")
    with pytest.raises(HomeAssistantError, match="offline"):
        await set_setpoint(hass, 26.5)
    assert updates(aioclient_mock) == []


@pytest.mark.parametrize("change", [{"v83": 0}, {"v83": 1}, {"v83": 3}, {"v83": 4}, {"v82": 0}, {"v82": None}])
async def test_no_setpoint_write_unless_a_temperature_in_multi_mode(hass, aioclient_mock, change):
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    entry = await add_entry(hass)

    # The channel changed after the last poll: the write itself has to notice.
    mock_cloud(aioclient_mock, {**pins, **change})
    with pytest.raises(HomeAssistantError, match="Multi mode"):
        await set_setpoint(hass, 26.5)
    assert updates(aioclient_mock) == []

    await entry.runtime_data.async_refresh()
    assert hass.states.get("number.rex_lamp_b_period_4_setpoint").state == "unavailable"
    assert hass.states.get("number.rex_lamp_a_period_4_setpoint").state == "25.0"


async def test_light_times_only_in_day_night_mode(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_2"))
    await add_entry(hass)
    assert hass.states.get("sensor.rex_light_mode").state == "constant"
    assert float(hass.states.get("sensor.rex_light_low_alarm").state) == 15
    assert hass.states.get("sensor.rex_light_on_time").state == "unknown"


@pytest.mark.parametrize(
    ("change", "control", "output"),
    [({"v112": 1, "v10": "25.0C"}, "heating", "on"), ({"v112": 2, "v10": "25.0C", "v6": 0.0}, "cooling", "off")],
)
async def test_light_channel_used_as_a_thermostat(hass, aioclient_mock, change, control, output):
    mock_cloud(aioclient_mock, {**fixture("connected_2"), **change})
    await add_entry(hass)
    assert hass.states.get("sensor.rex_light_control").state == control
    assert hass.states.get("binary_sensor.rex_light").state == output


@pytest.mark.parametrize(("value", "mode"), [(1, "day_night"), (2, "multi"), (3, "periodic"), (4, "seasonal"), (9, "unknown")])
async def test_modes(hass, aioclient_mock, value, mode):
    mock_cloud(aioclient_mock, {**fixture("connected_2"), "v113": value})
    await add_entry(hass)
    assert hass.states.get("sensor.rex_light_mode").state == mode


async def test_pro_humidity_is_not_shown_as_temperature(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_3"))
    entry = MockConfigEntry(domain=DOMAIN, title="Rex", data={"model": "connected_pro", "token": TOKEN})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.rex_light_temperature") is None


async def test_periodic(hass, aioclient_mock):
    pins = {**fixture("connected_2"), "v55": 45, "v116": 7}
    mock_cloud(aioclient_mock, {**pins, "v113": 3})
    entry = await add_entry(hass)
    names = ("on_time", "off_time", "periodic_interval", "periodic_duration")
    states = lambda: [hass.states.get(f"sensor.rex_light_{name}").state for name in names]
    assert states()[:2] == ["07:00", "18:30"]
    assert [float(value) for value in states()[2:]] == [45, 7]

    mock_cloud(aioclient_mock, {**pins, "v113": 0})
    await entry.runtime_data.async_refresh()
    assert states() == ["unknown"] * 4


async def switch(hass, action):
    await hass.services.async_call("switch", action, {"entity_id": "switch.rex_light"}, blocking=True)


@pytest.mark.parametrize("mode", [0, 1])
async def test_switch(hass, aioclient_mock, mode):
    pins = {**fixture("connected_2"), "v113": mode}
    mock_cloud(aioclient_mock, pins)
    await add_entry(hass)
    assert hass.states.get("switch.rex_light").state == "on"
    await switch(hass, "turn_on")
    assert updates(aioclient_mock) == []

    sent = []

    async def store(pin, value):
        sent.append((pin, value))
        mock_cloud(aioclient_mock, {**pins, pin: float(value), "v6": 100.0 if value else 0.0})

    hass.config_entries.async_entries(DOMAIN)[0].runtime_data.client.async_set_pin = store
    await switch(hass, "turn_off")
    assert hass.states.get("switch.rex_light").state == "off"
    await switch(hass, "turn_on")
    assert hass.states.get("switch.rex_light").state == "on"
    assert sent == [("v93", 0), ("v93", 25)]


@pytest.mark.parametrize("change", [{"v113": 2}, {"v113": 3}, {"v113": 4}, {"v112": 1}, {"v114": 1}, {"v114": None}])
async def test_switch_refuses_other_settings(hass, aioclient_mock, change):
    pins = fixture("connected_2")
    mock_cloud(aioclient_mock, pins)
    entry = await add_entry(hass)
    mock_cloud(aioclient_mock, {**pins, **change})
    with pytest.raises(HomeAssistantError, match="constant or day and night"):
        await switch(hass, "turn_off")
    assert updates(aioclient_mock) == []
    await entry.runtime_data.async_refresh()
    assert hass.states.get("switch.rex_light").state == "unavailable"


@pytest.mark.parametrize(
    ("change", "output_type", "setpoint", "number_state"),
    [
        ({"v54": 0, "v8": "29.4C"}, "pulse", "29.4", "26.0"),
        ({"v52": 0, "v8": "29.4%"}, "dimming", "unknown", "unavailable"),
    ],
)
async def test_heating_channel_pulse_and_fixed(hass, aioclient_mock, change, output_type, setpoint, number_state):
    """As read from a Connected 2: fixed control turns the setpoint into a percentage."""
    mock_cloud(aioclient_mock, {**fixture("connected_2"), **change})
    await add_entry(hass)
    assert hass.states.get("sensor.rex_lamp_a_output_type").state == output_type
    assert hass.states.get("sensor.rex_lamp_a_current_setpoint").state == setpoint
    assert hass.states.get("number.rex_lamp_a_period_2_setpoint").state == number_state


async def test_switch_off_a_light_the_schedule_turned_on(hass, aioclient_mock, monkeypatch, caplog):
    """The light can be on while v93 is 0, so 0 still has to be sent."""
    monkeypatch.setattr("custom_components.microclimate_evo.coordinator.READ_BACK_DELAY", 0)
    pins = fixture("connected_3")
    assert (pins["v93"], pins["v6"]) == (0, 100)
    mock_cloud(aioclient_mock, pins)
    await add_entry(hass)
    assert hass.states.get("switch.rex_light").state == "on"
    aioclient_mock.get(f"{BASE_URL}/update", text="")
    await switch(hass, "turn_off")
    assert updates(aioclient_mock) == [{"token": TOKEN, "v93": "0"}]
    assert hass.states.get("switch.rex_light").state == "on"  # the output did not follow in this test
    assert "has not acted on it yet" in caplog.text


LAMP_B_TIMES = [f"v{pin}" for pin in range(62, 78, 2)]


def stored_time(seconds):
    return f"{seconds}\0{seconds}\0Etc/UTC\x000"


class FakeCloud:
    """Keeps what is written, as Blynk does, and records the requests."""

    def __init__(self, aioclient_mock, pins, fail_after=None):
        self.pins = dict(pins)
        self.sent = []
        self.online = True
        self.fail_after = fail_after
        aioclient_mock.clear_requests()
        for path, answer in (
            ("getAll", lambda: json.dumps(self.pins)),
            ("isHardwareConnected", lambda: json.dumps(self.online)),
        ):
            aioclient_mock.get(f"{BASE_URL}/{path}", side_effect=self._reply(answer))
        aioclient_mock.get(f"{BASE_URL}/update", side_effect=self._update)

    def _reply(self, answer):
        async def reply(method, url, data):
            return AiohttpClientMockResponse(method, url, text=answer())

        return reply

    async def _update(self, method, url, data):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            return AiohttpClientMockResponse(method, url, status=500)
        pin = next(key for key in url.query if key != "token")
        parts = url.query.getall(pin)
        self.sent.append((pin, parts))
        self.pins[pin] = "\0".join(parts) if len(parts) > 1 else float(parts[0])
        times = [int(self.pins[p].split("\0")[0]) for p in LAMP_B_TIMES]
        assert times == sorted(set(times)), "the thermostat would reorder the periods"
        return AiohttpClientMockResponse(method, url, text="")


async def set_time(hass, value, period=4):
    await hass.services.async_call(
        "time", "set_value", {"entity_id": f"time.rex_lamp_b_period_{period}_time", "time": value}, blocking=True
    )


async def test_write_time(hass, aioclient_mock):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    assert len(hass.states.async_all("time")) == 16
    assert hass.states.get("time.rex_lamp_b_period_4_time").state == "09:00:00"
    await set_time(hass, "09:00:00")
    assert cloud.sent == []
    await set_time(hass, "09:30:20")
    assert cloud.sent == [("v68", ["34200", "34200", "Etc/UTC", "0"])]
    assert hass.states.get("time.rex_lamp_b_period_4_time").state == "09:30:00"
    assert hass.states.get("number.rex_lamp_b_period_4_setpoint").attributes["time"] == "09:30"
    await set_time(hass, "23:59:00", period=8)
    await set_time(hass, "00:01:00", period=1)
    assert [parts[0] for _, parts in cloud.sent[1:]] == ["86340", "60"]


@pytest.mark.parametrize(
    ("value", "change", "message"),
    [
        ("06:00:00", {}, "after period 3"),
        ("12:00:00", {}, "before period 5"),
        ("13:00:00", {}, "before period 5"),
        ("10:00:00", {"v83": 1}, "Multi mode"),
        ("10:00:00", {"v82": 0}, "Multi mode"),
        ("10:00:00", {"v66": None}, "no readable time"),
        ("10:00:00", {"v68": "32400"}, "unknown format"),
        ("10:00:00", {"v68": "32400\x0036000\0Etc/UTC\x000"}, "unknown format"),
    ],
)
async def test_time_refused(hass, aioclient_mock, value, change, message):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    cloud.pins.update(change)
    with pytest.raises(HomeAssistantError, match=f"{message}.*Nothing was changed"):
        await set_time(hass, value)
    assert cloud.sent == []


async def test_time_changed_by_the_cloud_is_an_error(hass, aioclient_mock, monkeypatch):
    monkeypatch.setattr("custom_components.microclimate_evo.coordinator.READ_BACK_DELAY", 0)
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    entry = await add_entry(hass)

    async def store(pin, value):
        mock_cloud(aioclient_mock, {**pins, pin: value.replace("Etc/UTC", "")})

    entry.runtime_data.client.async_set_pin = store
    with pytest.raises(HomeAssistantError, match="did not keep"):
        await set_time(hass, "10:00:00")


async def test_write_ramp(hass, aioclient_mock):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    entry = await add_entry(hass)
    call = {"entity_id": "number.rex_lamp_b_ramp_time", "value": 90}
    await hass.services.async_call("number", "set_value", call, blocking=True)
    assert cloud.sent == [("v78", ["90"])]
    assert float(hass.states.get("number.rex_lamp_b_ramp_time").state) == 90
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("number", "set_value", {**call, "value": 181}, blocking=True)
    cloud.pins["v83"] = 0
    with pytest.raises(HomeAssistantError, match="Multi mode"):
        await hass.services.async_call("number", "set_value", {**call, "value": 60}, blocking=True)
    assert len(cloud.sent) == 1
    await entry.runtime_data.async_refresh()
    assert hass.states.get("number.rex_lamp_b_ramp_time").state == "unavailable"


async def test_old_ramp_sensor_is_removed(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_3"))
    entry = await add_entry(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_channel_1_ramp", config_entry=entry)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get(old.entity_id) is None


async def set_schedule(hass, times, values, entity="sensor.rex_lamp_b_current_setpoint", **extra):
    periods = [{"time": at, "temperature": value} for at, value in zip(times, values, strict=True)]
    await hass.services.async_call(
        DOMAIN, "set_schedule", {"entity_id": entity, "periods": periods, **extra}, blocking=True
    )


VALUES = [20, 19.5, 24, 26, 28, 31, 28, 23]
GRID = [f"{hour:02}:00" for hour in range(0, 24, 3)]


@pytest.mark.parametrize(
    "times",
    [
        ["01:00", "04:00", "07:00", "10:00", "13:00", "16:00", "19:00", "22:00"],  # all later
        ["03:00", "07:00", "12:00", "16:00", "18:00", "20:00", "22:00", "23:59"],
        ["00:00", "00:01", "00:02", "00:03", "00:04", "00:05", "00:06", "00:07"],  # all earlier
        ["00:00", "09:00", "09:01", "09:02", "09:03", "09:04", "09:05", "23:59"],  # both ways
    ],
)
async def test_set_schedule(hass, aioclient_mock, times):
    """FakeCloud checks after every write that the times are still in order."""
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    before = dict(cloud.pins)
    await add_entry(hass)
    await set_schedule(hass, times, VALUES, ramp=60)
    seconds = [int(t[:2]) * 3600 + int(t[3:]) * 60 for t in times]
    assert [cloud.pins[pin] for pin in LAMP_B_TIMES] == [stored_time(s) for s in seconds]
    assert [cloud.pins[f"v{pin}"] for pin in range(63, 79, 2)] == VALUES
    assert cloud.pins["v78"] == 60
    changed = {pin for pin in before if before[pin] != cloud.pins[pin]}
    assert changed == {pin for pin, _ in cloud.sent}
    assert changed <= {f"v{pin}" for pin in range(62, 79)}

    cloud.sent.clear()
    await set_schedule(hass, GRID, VALUES)  # and back again
    assert [cloud.pins[pin] for pin in LAMP_B_TIMES] == [before[pin] for pin in LAMP_B_TIMES]
    assert cloud.pins["v78"] == 60


async def test_set_schedule_refusals(hass, aioclient_mock):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    for times, values in ((GRID[:7], VALUES[:7]), (["03:00", *GRID[1:]], VALUES), (GRID, [*VALUES[:7], 41])):
        with pytest.raises(vol.Invalid):
            await set_schedule(hass, times, values)
    with pytest.raises(vol.Invalid):
        await set_schedule(hass, GRID, VALUES, ramp=181)
    for entity in ("sensor.rex_lamp_b_temperature", "sensor.rex_light_temperature"):
        with pytest.raises(ServiceValidationError, match="current setpoint"):
            await set_schedule(hass, GRID, VALUES, entity=entity)

    pins = dict(cloud.pins)
    for change, message in (
        ({"v83": 1}, "Multi mode"),
        ({"v82": 0}, "Multi mode"),
        ({"v66": stored_time(0)}, "not in order"),
        ({"v68": "32400"}, "unknown format"),
    ):
        cloud.pins = {**pins, **change}
        with pytest.raises(HomeAssistantError, match=f"{message}.*Nothing was changed"):
            await set_schedule(hass, GRID, VALUES)
    cloud.pins = pins
    cloud.online = False
    with pytest.raises(HomeAssistantError, match="offline. Nothing was changed"):
        await set_schedule(hass, GRID, VALUES)
    assert cloud.sent == []


async def test_set_schedule_failure_part_way(hass, aioclient_mock):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"), fail_after=2)
    await add_entry(hass)
    with pytest.raises(HomeAssistantError, match="^The schedule may be part-changed.*HTTP 500$"):
        await set_schedule(hass, ["00:00", *GRID[2:], "23:00"], VALUES)
    assert len(cloud.sent) == 2
    # The entities show what the thermostat now holds.
    assert hass.states.get("number.rex_lamp_b_period_1_setpoint").state == "20.0"


async def test_polling_interval_option(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_2"))
    entry = await add_entry(hass)
    assert entry.runtime_data.update_interval == timedelta(seconds=30)
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(flow["flow_id"], {"poll_interval": 5})
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"poll_interval": 60})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=60)


LAST_REPORTED = "sensor.rex_last_reported"


def last_reported(hass):
    return hass.states.get(LAST_REPORTED).state


async def test_last_reported(hass, aioclient_mock, freezer):
    freezer.move_to("2026-12-22 16:00:10+00:00")
    cloud = FakeCloud(aioclient_mock, fixture("connected_2"))
    entry = await add_entry(hass)
    assert last_reported(hass) == "unknown"

    freezer.tick(60)
    cloud.pins["v27"] = stored_time(37000)  # minutes slow, which must not matter
    await entry.runtime_data.async_refresh()
    assert last_reported(hass) == "2026-12-22T16:01:00+00:00"

    freezer.tick(600)
    cloud.pins["v0"] = 1.0  # a pin other than the clock can be changed from the app
    await entry.runtime_data.async_refresh()
    assert last_reported(hass) == "2026-12-22T16:01:00+00:00"


async def test_last_reported_is_restored(hass, aioclient_mock):
    at = "2026-12-22T15:00:00+00:00"
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(LAST_REPORTED, at),
                {"native_value": {"__type": "<class 'datetime.datetime'>", "isoformat": at},
                 "native_unit_of_measurement": None},
            )
        ],
    )
    mock_cloud(aioclient_mock, fixture("connected_2"))
    await add_entry(hass)
    assert last_reported(hass) == at


PLUG = "switch.plug"


class Automation:
    """The blueprint, run on a fake clock with a plug and a last reported sensor."""

    def __init__(self, hass, freezer):
        self.hass, self.freezer = hass, freezer
        self.alerts = async_mock_service(hass, "test", "alert")
        self.plug_calls = []
        self.revives = self.reporting = self.plug_works = True

    async def start(self, plug=PLUG):
        for action in ("turn_on", "turn_off"):
            self.hass.services.async_register("switch", action, self._switch)
        self.hass.states.async_set(PLUG, "on")
        self._report()
        path = Path(__file__).parents[1] / "blueprints/automation/microclimate_evo/evo_not_reporting.yaml"
        blueprint = Blueprint(load_yaml(path), expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA)
        inputs = {"last_reported": LAST_REPORTED, "alert": [{"action": "test.alert", "data": {"text": "{{ message }}"}}]}
        if plug:
            inputs["plug"] = plug
        config = BlueprintInputs(blueprint, {"use_blueprint": {"path": "x", "input": inputs}})
        config.validate()
        assert await async_setup_component(self.hass, "automation", {"automation": {"alias": "evo", **config.async_substitute()}})
        await self.hass.async_block_till_done()

    async def _switch(self, call):
        assert call.data["entity_id"] == [PLUG]
        self.plug_calls.append(call.service)
        if call.service == "turn_off":
            self.hass.states.async_set(PLUG, "off")
        elif self.plug_works:
            self.hass.states.async_set(PLUG, "on")
            self.reporting = self.revives

    def _report(self):
        self.hass.states.async_set(LAST_REPORTED, dt_util.utcnow().replace(second=0, microsecond=0).isoformat())

    async def run(self, minutes):
        for _ in range(minutes * 4):
            self.freezer.tick(15)
            if self.reporting:
                self._report()
            async_fire_time_changed(self.hass)
            # async_block_till_done would wait for the script's delays in real time.
            for _ in range(30):
                await asyncio.sleep(0)

    def texts(self):
        return [call.data["text"] for call in self.alerts]


@pytest.fixture
async def automation(hass, freezer):
    freezer.move_to("2026-12-22 16:00:00+00:00")
    yield Automation(hass, freezer)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.evo"}, blocking=True)


async def test_blueprint_resets_and_reports_success(automation):
    await automation.start()
    await automation.run(60)
    assert automation.plug_calls == automation.texts() == []
    automation.reporting = False
    await automation.run(14)
    assert automation.plug_calls == []
    await automation.run(6)
    assert automation.plug_calls == ["turn_off", "turn_on"]
    assert len(automation.alerts) == 1 and "reporting again" in automation.texts()[0]


async def test_blueprint_limits_resets(automation):
    await automation.start()
    automation.reporting = automation.revives = False
    await automation.run(5 * 60)
    assert automation.plug_calls == ["turn_off", "turn_on"]
    assert len(automation.alerts) == 1 and "still not reporting" in automation.texts()[0]
    await automation.run(2 * 60)
    assert automation.plug_calls == ["turn_off", "turn_on"] * 2


async def test_blueprint_reports_a_plug_that_stays_off(automation):
    await automation.start()
    automation.reporting = automation.plug_works = False
    await automation.run(40)
    assert automation.plug_calls == ["turn_off"] + ["turn_on"] * 20
    assert "did not turn back on" in automation.texts()[0]


async def test_blueprint_turns_on_a_plug_found_off(hass, automation):
    await automation.start()
    hass.states.async_set(PLUG, "off")
    automation.reporting = False
    await automation.run(5)
    assert automation.plug_calls == ["turn_on"]
    assert "found off" in automation.texts()[0]


async def test_blueprint_ignores_a_cloud_outage(hass, automation):
    await automation.start()
    old = hass.states.get(LAST_REPORTED).state
    automation.reporting = False
    hass.states.async_set(LAST_REPORTED, "unavailable")
    await automation.run(120)
    hass.states.async_set(LAST_REPORTED, old)  # the cloud is back before the Evo
    await automation.run(10)
    automation.reporting = True
    await automation.run(30)
    assert automation.plug_calls == automation.texts() == []


async def test_blueprint_without_a_plug(automation):
    await automation.start(plug=None)
    automation.reporting = False
    await automation.run(60)
    assert automation.plug_calls == []
    assert len(automation.alerts) == 1 and "last reported at" in automation.texts()[0]


async def test_blueprint_turns_the_plug_on_after_a_restart_midway(hass, automation):
    hass.set_state(CoreState.starting)
    await automation.start()
    hass.states.async_set(PLUG, "off")
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await automation.run(1)
    assert automation.plug_calls == ["turn_on"]


@pytest.mark.parametrize(
    ("change", "online", "unit", "reason"),
    [
        ({}, "true", "°C", None),
        ({}, "false", "°C", "offline"),
        ({"v53": 1}, "true", "°C", "mode"),
        ({"v52": 0, "v8": "29.4%"}, "true", "%", "control"),
        ({"v36": "21600\x0021600\x00Etc/UTC\x000"}, "true", "°C", "order"),
        ({"v8": "80.1F"}, "true", "°F", "unit"),
    ],
)
async def test_schedule_attributes(hass, aioclient_mock, change, online, unit, reason):
    pins = json.loads((Path(__file__).parent / "fixtures/connected_2.json").read_text()) | change
    mock_cloud(aioclient_mock, pins=pins, online=online)
    await add_entry(hass)
    attributes = hass.states.get("sensor.rex_lamp_a_current_setpoint").attributes
    assert attributes["schedule"][0] == {"time": "03:00", "temperature": 19.0}
    assert attributes["schedule"][7] == {"time": "23:59", "temperature": 19.5}
    assert (attributes["channel"], attributes["ramp"], attributes["schedule_unit"]) == (1, 120, unit)
    assert (attributes["editable"], attributes["read_only_reason"]) == (reason is None, reason)
    assert "schedule" not in hass.states.get("sensor.rex_lamp_a_temperature").attributes


async def test_card_is_served(hass, hass_client_no_auth):
    pytest.importorskip("hass_frontend")
    assert await async_setup_component(hass, "frontend", {})
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_client_no_auth()
    with patch("homeassistant.components.onboarding.async_is_onboarded", return_value=True):
        page = await (await client.get("/")).text()
    # A saved page from before an update must load the current card, so the address is fixed.
    url = "/api/microclimate_evo/evo-schedule-card.js"
    assert f'"{url}"' in page
    response = await client.get(url)
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-cache"
    assert "javascript" in response.headers["Content-Type"]
    assert "evo-schedule-card" in await response.text()
    again = await client.get(url, headers={"If-None-Match": response.headers["ETag"]})
    assert again.status == 304


async def test_setpoints_are_rounded_to_half_degrees(hass, aioclient_mock):
    cloud = FakeCloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    assert hass.states.get("number.rex_lamp_b_period_4_setpoint").attributes["step"] == 0.5
    await set_setpoint(hass, 26.2)  # it is 26.0
    assert cloud.sent == []
    await set_setpoint(hass, 26.9)
    assert cloud.sent == [("v69", ["27.0"])]
    await set_schedule(hass, GRID, [20.7, 19.8, 19.2, 22.7, 26.9, 27.2, 24.2, 22])
    assert [cloud.pins[f"v{pin}"] for pin in range(63, 79, 2)] == [20.5, 20, 19, 22.5, 27, 27, 24, 22]
