"""Service: reset counters/ledgers, for one or more entities or everything."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

SERVICE_RESET = "reset"
ATTR_ENTITY_ID = "entity_id"

RESET_SCHEMA = vol.Schema({vol.Optional(ATTR_ENTITY_ID): cv.entity_ids})


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the domain services once (idempotent)."""
    if hass.services.has_service(DOMAIN, SERVICE_RESET):
        return

    async def reset(call: ServiceCall) -> None:
        targets = call.data.get(ATTR_ENTITY_ID)
        unique_ids: set[str] | None = None
        if targets:
            registry = er.async_get(hass)
            unique_ids = {
                entry.unique_id
                for entity_id in targets
                if (entry := registry.async_get(entity_id)) is not None and entry.platform == DOMAIN
            }
        for config_entry in hass.config_entries.async_loaded_entries(DOMAIN):
            await config_entry.runtime_data.async_reset(unique_ids)

    hass.services.async_register(DOMAIN, SERVICE_RESET, reset, RESET_SCHEMA)
