"""Tests against a mocked Blynk cloud."""
import json
import re
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

from custom_components.microclimate_evo.config_flow import _unique_id
from custom_components.microclimate_evo.const import BASE_URL, DOMAIN, SCAN_INTERVAL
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
    async_fire_time_changed(hass, dt_util.utcnow() + SCAN_INTERVAL * 2)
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
    return sorted(s.entity_id for s in hass.states.async_all("number"))


async def test_two_heating_channels(hass, aioclient_mock):
    mock_cloud(aioclient_mock, fixture("connected_3"))
    await add_entry(hass)
    state = lambda entity: hass.states.get(entity).state
    assert float(state("sensor.rex_lamp_a_temperature")) == pytest.approx(25.32, abs=0.01)
    assert state("sensor.rex_lamp_a_current_setpoint") == "25.4"
    assert state("sensor.rex_lamp_b_current_setpoint") == "26.3"
    assert float(state("sensor.rex_lamp_b_power")) == pytest.approx(32.94, abs=0.01)
    assert float(state("sensor.rex_light_temperature")) == pytest.approx(23.96, abs=0.01)
    assert float(state("sensor.rex_lamp_a_ramp_time")) == 120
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
        mock_cloud(aioclient_mock, {**pins, "v69": 26.4})
        return AiohttpClientMockResponse(method, url, text="")

    aioclient_mock.get(f"{BASE_URL}/update", side_effect=store)
    sent = []
    client = hass.config_entries.async_entries(DOMAIN)[0].runtime_data.client
    original = client.async_set_pin

    async def record(pin, value):
        sent.append((pin, value))
        await original(pin, value)

    client.async_set_pin = record
    await set_setpoint(hass, 26.4)
    assert sent == [("v69", 26.4)]
    assert hass.states.get("number.rex_lamp_b_period_4_setpoint").state == "26.4"


async def test_write_failures(hass, aioclient_mock, monkeypatch):
    monkeypatch.setattr("custom_components.microclimate_evo.coordinator.READ_BACK_DELAY", 0)
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    await add_entry(hass)
    with pytest.raises(ServiceValidationError):
        await set_setpoint(hass, 41)

    aioclient_mock.get(f"{BASE_URL}/update", text="")
    with pytest.raises(HomeAssistantError, match="did not keep"):
        await set_setpoint(hass, 26.4)
    assert updates(aioclient_mock) == [{"token": TOKEN, "v69": "26.4"}]

    mock_cloud(aioclient_mock, pins, online="false")
    with pytest.raises(HomeAssistantError, match="offline"):
        await set_setpoint(hass, 26.4)
    assert updates(aioclient_mock) == []


@pytest.mark.parametrize("change", [{"v83": 0}, {"v83": 1}, {"v83": 3}, {"v83": 4}, {"v82": 0}, {"v82": None}])
async def test_no_setpoint_write_unless_a_temperature_in_multi_mode(hass, aioclient_mock, change):
    pins = fixture("connected_3")
    mock_cloud(aioclient_mock, pins)
    entry = await add_entry(hass)

    # The channel changed after the last poll: the write itself has to notice.
    mock_cloud(aioclient_mock, {**pins, **change})
    with pytest.raises(HomeAssistantError, match="Multi mode"):
        await set_setpoint(hass, 26.4)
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
    url = re.search(r"/microclimate_evo/evo-schedule-card\.js\?v=[0-9a-f]{12}", page)
    response = await client.get(url[0])
    assert response.status == 200
    assert "javascript" in response.headers["Content-Type"]
    assert "evo-schedule-card" in await response.text()
