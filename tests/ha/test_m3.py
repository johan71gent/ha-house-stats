"""Reset service and diagnostics."""

from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.house_stats.const import DOMAIN
from custom_components.house_stats.diagnostics import async_get_config_entry_diagnostics

from .conftest import MOTION_CAT, MOTION_GANG
from .test_integration import CAT, GANG, T0, _pulse, _setup, _sources


async def _advance(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def test_reset_single_entity(hass: HomeAssistant, freezer, mock_entry, hass_storage):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    for _ in range(2):
        await _pulse(hass, freezer, MOTION_GANG, "Gang")
        await _pulse(hass, freezer, MOTION_CAT, "Bowke")
    await _advance(hass, freezer, 61)
    assert hass.states.get(GANG).state == "2"
    assert hass.states.get(CAT).state == "2"

    await hass.services.async_call(DOMAIN, "reset", {"entity_id": GANG}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(GANG).state == "0"  # forced write, no 60 s wait
    assert hass.states.get(CAT).state == "2"  # untouched
    # persisted immediately
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["motion"][MOTION_GANG]["buckets"] == {}
    assert stored["motion"][MOTION_CAT]["buckets"] != {}


async def test_reset_everything(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    await _pulse(hass, freezer, MOTION_GANG, "Gang")
    await _pulse(hass, freezer, MOTION_CAT, "Bowke")
    await hass.services.async_call(DOMAIN, "reset", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(GANG).state == "0"
    assert hass.states.get(CAT).state == "0"


async def test_diagnostics(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    await _pulse(hass, freezer, MOTION_GANG, "Gang")

    diag = await async_get_config_entry_diagnostics(hass, mock_entry)
    import json

    json.dumps(diag)  # must be serialisable for the download
    assert diag["time_zone"] == "Europe/Brussels"
    assert diag["motion"][MOTION_GANG]["today"] == 1
    assert diag["display_names"][MOTION_GANG] == "Gang"
    assert "Boiler" in diag["appliances"]
    assert diag["appliances"]["Boiler"]["running"] is False
    assert diag["sources"][MOTION_GANG]["state"] == "off"
