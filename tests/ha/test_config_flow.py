"""Main config flow, appliance subentry flow (add + reconfigure) and options flow."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.house_stats.const import (
    CONF_COUNTER_ENTITIES,
    CONF_DIP_TOLERANCE_S,
    CONF_HYSTERESIS_W,
    CONF_MIN_DURATION_S,
    CONF_MOTION_ENTITIES,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_THRESHOLD_W,
    CONF_WRITE_INTERVAL,
    DOMAIN,
    SUBENTRY_APPLIANCE,
)

from .conftest import LIGHT, MOTION_GANG, set_motion


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    set_motion(hass, MOTION_GANG, False, "Gang")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_MOTION_ENTITIES: [MOTION_GANG], CONF_COUNTER_ENTITIES: [LIGHT]},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "House Stats"
    assert result["data"] == {CONF_MOTION_ENTITIES: [MOTION_GANG], CONF_COUNTER_ENTITIES: [LIGHT]}
    assert result["result"].state.name == "LOADED"


async def test_appliance_subentry_add_and_reconfigure(hass: HomeAssistant, mock_entry) -> None:
    set_motion(hass, MOTION_GANG, False, "Gang")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert len(mock_entry.subentries) == 1  # the boiler from the fixture

    result = await hass.config_entries.subentries.async_init(
        (mock_entry.entry_id, SUBENTRY_APPLIANCE), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Wasmachine",
            CONF_POWER_ENTITY: "sensor.rel6_power",
            CONF_THRESHOLD_W: 20,
            CONF_HYSTERESIS_W: 10,
            CONF_MIN_DURATION_S: 300,
            CONF_DIP_TOLERANCE_S: 600,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(mock_entry.subentries) == 2
    new = next(s for s in mock_entry.subentries.values() if s.title == "Wasmachine")
    assert new.data[CONF_POWER_ENTITY] == "sensor.rel6_power"
    # the reload picked it up: its entities exist
    assert hass.states.get("sensor.wasmachine_cycles") is not None
    assert hass.states.get("binary_sensor.wasmachine_running") is not None

    # reconfigure: raise the threshold
    result = await hass.config_entries.subentries.async_init(
        (mock_entry.entry_id, SUBENTRY_APPLIANCE),
        context={"source": "reconfigure", "subentry_id": new.subentry_id},
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Wasmachine",
            CONF_POWER_ENTITY: "sensor.rel6_power",
            CONF_THRESHOLD_W: 25,
            CONF_HYSTERESIS_W: 10,
            CONF_MIN_DURATION_S: 300,
            CONF_DIP_TOLERANCE_S: 600,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.subentries[new.subentry_id].data[CONF_THRESHOLD_W] == 25


async def test_options_flow_updates_sources_and_interval(hass: HomeAssistant, mock_entry) -> None:
    set_motion(hass, MOTION_GANG, False, "Gang")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_MOTION_ENTITIES: [MOTION_GANG], CONF_WRITE_INTERVAL: 30},
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.data == {CONF_MOTION_ENTITIES: [MOTION_GANG]}
    assert mock_entry.options == {CONF_WRITE_INTERVAL: 30}
    assert mock_entry.runtime_data.write_interval_s == 30
    # the dropped counter no longer has an entity after the reload
    assert hass.states.get("sensor.house_stats_lamp_keuken_switch_ons") is None
