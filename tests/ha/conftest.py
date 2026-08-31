"""Fixtures for the Home Assistant layer (skipped without HA, e.g. plain Windows venv)."""

import pytest

pytest.importorskip("homeassistant")
pytest.importorskip("pytest_homeassistant_custom_component")

from homeassistant.config_entries import ConfigSubentryData  # noqa: E402
from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.house_stats.const import (  # noqa: E402
    CONF_COUNTER_ENTITIES,
    CONF_MOTION_ENTITIES,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_THRESHOLD_W,
    DOMAIN,
    SUBENTRY_APPLIANCE,
)

MOTION_GANG = "binary_sensor.motion_sensor_gang_occupancy"
MOTION_CAT = "binary_sensor.motion_bowke_occupancy"
LIGHT = "light.keuken"
POWER = "sensor.boiler_power"
ENERGY = "sensor.boiler_energy"
PRICE = "sensor.nord_pool_price"

BOILER_SUBENTRY = ConfigSubentryData(
    data={
        CONF_NAME: "Boiler",
        CONF_POWER_ENTITY: POWER,
        CONF_THRESHOLD_W: 100,
        "hysteresis_w": 50,
        "min_duration_s": 120,
        "dip_tolerance_s": 300,
    },
    subentry_type=SUBENTRY_APPLIANCE,
    title="Boiler",
    unique_id=None,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
async def brussels_time_zone(hass):
    await hass.config.async_set_time_zone("Europe/Brussels")


@pytest.fixture
def entry_data():
    return {CONF_MOTION_ENTITIES: [MOTION_GANG, MOTION_CAT], CONF_COUNTER_ENTITIES: [LIGHT]}


@pytest.fixture
def subentries():
    return [BOILER_SUBENTRY]


@pytest.fixture
def mock_entry(hass, entry_data, subentries) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="House Stats",
        data=entry_data,
        options={},
        subentries_data=subentries,
    )
    entry.add_to_hass(hass)
    return entry


def set_motion(hass, entity_id, on: bool, name: str | None = None):
    attrs = {"device_class": "occupancy"}
    if name:
        attrs["friendly_name"] = name
    hass.states.async_set(entity_id, "on" if on else "off", attrs)


def set_light(hass, on: bool):
    hass.states.async_set(LIGHT, "on" if on else "off", {"friendly_name": "Lamp keuken"})


def set_power(hass, watts):
    hass.states.async_set(POWER, str(watts), {"unit_of_measurement": "W", "device_class": "power"})


def set_energy(hass, kwh):
    hass.states.async_set(
        ENERGY, str(kwh), {"unit_of_measurement": "kWh", "device_class": "energy"}
    )


def set_price(hass, eur_kwh):
    hass.states.async_set(PRICE, str(eur_kwh), {"unit_of_measurement": "EUR/kWh"})
