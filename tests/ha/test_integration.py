"""Setup, motion counting with throttle, appliance cycles, facts and persistence."""

from datetime import timedelta

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.house_stats.const import DOMAIN

from .conftest import (
    LIGHT,
    MOTION_CAT,
    MOTION_GANG,
    set_light,
    set_motion,
    set_power,
)

# Not midnight and not on a :00/:15 boundary; see capacity_tariff test learnings.
T0 = "2026-08-31T10:00:05+00:00"

GANG = "sensor.house_stats_gang_motion"
CAT = "sensor.house_stats_bowke_motion"
LAMP = "sensor.house_stats_lamp_keuken_switch_ons"
FACT = "sensor.house_stats_fact_of_the_day"
CYCLES = "sensor.boiler_cycles"
RUNNING = "binary_sensor.boiler_running"


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _advance(hass, freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


def _sources(hass):
    set_motion(hass, MOTION_GANG, False, "Gang")
    set_motion(hass, MOTION_CAT, False, "Bowke")
    set_light(hass, False)
    set_power(hass, 8)


async def _pulse(hass, freezer, entity_id, name):
    """off -> on -> off, advancing a second on each edge."""
    await _advance(hass, freezer, 1)
    set_motion(hass, entity_id, True, name)
    await hass.async_block_till_done()
    await _advance(hass, freezer, 1)
    set_motion(hass, entity_id, False, name)
    await hass.async_block_till_done()


async def test_entities_created(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    for entity_id in (GANG, CAT, LAMP, FACT, CYCLES, RUNNING):
        assert hass.states.get(entity_id) is not None, entity_id
    assert hass.states.get(GANG).state == "0"
    assert hass.states.get(RUNNING).state == "off"
    assert hass.states.get(FACT).state in ("unknown", "")  # quiet house: no facts yet


async def test_motion_counts_with_throttled_writes(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)

    await _pulse(hass, freezer, MOTION_GANG, "Gang")  # first update after add: writes
    assert hass.states.get(GANG).state == "1"
    baseline = hass.states.get(GANG)

    for _ in range(3):  # three more pulses within the 60 s window: counted, not written
        await _pulse(hass, freezer, MOTION_GANG, "Gang")
    assert hass.states.get(GANG).state == "1"
    assert hass.states.get(GANG).last_updated == baseline.last_updated

    await _advance(hass, freezer, 61)  # a tick beyond the window flushes the count
    assert hass.states.get(GANG).state == "4"
    attrs = hass.states.get(GANG).attributes
    assert attrs["total_7d"] == 4
    assert sum(attrs["per_hour"]) == 4
    assert attrs["busiest_day"] == "2026-08-31"


async def test_counter_counts_only_off_to_on(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    for _ in range(2):
        await _advance(hass, freezer, 1)
        set_light(hass, True)
        await hass.async_block_till_done()
        await _advance(hass, freezer, 1)
        set_light(hass, False)
        await hass.async_block_till_done()
    await _advance(hass, freezer, 1)
    set_light(hass, True)  # third genuine off -> on
    await hass.async_block_till_done()
    # an update of an already-on light (attribute change) must NOT count
    hass.states.async_set(LIGHT, "on", {"friendly_name": "Lamp keuken", "brightness": 128})
    await hass.async_block_till_done()
    await _advance(hass, freezer, 61)
    assert hass.states.get(LAMP).state == "3"


async def test_boiler_cycle_end_to_end(hass: HomeAssistant, freezer, mock_entry):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    assert hass.states.get(RUNNING).state == "off"

    await _advance(hass, freezer, 1)
    set_power(hass, 550)  # heating starts
    await hass.async_block_till_done()
    assert hass.states.get(RUNNING).state == "on"  # flip forces the write immediately

    for i in range(8):  # 4 minutes of heating, samples every 30 s
        await _advance(hass, freezer, 30)
        set_power(hass, 550 + i)
        await hass.async_block_till_done()

    set_power(hass, 6)  # back to standby -> dip starts
    await hass.async_block_till_done()
    assert hass.states.get(RUNNING).state == "on"  # dip still counts as running
    for _ in range(12):  # 6 min: dip tolerance (300 s) expires via the 30 s tick
        await _advance(hass, freezer, 30)

    assert hass.states.get(RUNNING).state == "off"
    cycles = hass.states.get(CYCLES)
    assert cycles.state == "1"
    attrs = cycles.attributes
    assert len(attrs["cycles"]) == 1
    cycle = attrs["cycles"][0]
    assert cycle["duration_min"] == pytest.approx(4.0, abs=0.2)
    assert cycle["kwh"] == pytest.approx(0.55 * 4 / 60, rel=0.05)  # integral fallback
    assert cycle["cost_eur"] is None
    assert attrs["record_day"] == {"date": "2026-08-31", "count": 1}
    # and the fact sensor now has appliance material
    assert "Boiler" in " ".join(hass.states.get(FACT).attributes["all_candidates"])


async def test_state_survives_reload(hass: HomeAssistant, freezer, mock_entry, hass_storage):
    freezer.move_to(T0)
    _sources(hass)
    await _setup(hass, mock_entry)
    for _ in range(3):
        await _pulse(hass, freezer, MOTION_CAT, "Bowke")
    await _advance(hass, freezer, 61)
    assert hass.states.get(CAT).state == "3"

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{mock_entry.entry_id}" in hass_storage

    await _setup(hass, mock_entry)
    assert hass.states.get(CAT).state == "3"  # today count restored from the Store
