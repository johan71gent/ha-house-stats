"""House Stats — behavioural statistics of the house ("weetjes") for Home Assistant.

The HA-independent calculation core lives in ``core/``. This package wraps it: a
push-mode coordinator fed by existing entities, appliance subentries, persistent storage
and throttled entities whose heavy attributes stay out of the recorder.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, STORAGE_VERSION
from .coordinator import HouseStatsCoordinator
from .services import async_register_services

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type HouseStatsConfigEntry = ConfigEntry[HouseStatsCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services (config entries carry the actual setup)."""
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: HouseStatsConfigEntry) -> bool:
    """Set up from a config entry."""
    coordinator = HouseStatsCoordinator(hass, entry)
    await coordinator.async_setup()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HouseStatsConfigEntry) -> bool:
    """Unload a config entry (persists the ledgers first)."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the persisted statistics when the entry is removed."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Options, sources or subentries changed: reload."""
    await hass.config_entries.async_reload(entry.entry_id)
