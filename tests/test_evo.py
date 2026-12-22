"""Tests against a mocked Blynk cloud. Pin names and values are made up."""
import aiohttp
import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.microclimate_evo.config_flow import _unique_id
from custom_components.microclimate_evo.const import BASE_URL, DOMAIN, SCAN_INTERVAL
from custom_components.microclimate_evo.diagnostics import async_get_config_entry_diagnostics

TOKEN = "secret-token-1"
PINS = {"v1": 21.5, "v2": "text", "v3": [1, 2], "v4": f"x{TOKEN}x"}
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


async def test_only_reads(hass, aioclient_mock):
    mock_cloud(aioclient_mock)
    await add_entry(hass)
    assert {call[1].path.rsplit("/", 1)[1] for call in aioclient_mock.mock_calls} == {"getAll", "isHardwareConnected"}
