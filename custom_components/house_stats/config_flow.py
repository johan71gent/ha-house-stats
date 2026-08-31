"""Config flow: main entry (motion sensors + counters) with appliance subentries."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.binary_sensor import DOMAIN as BINARY_SENSOR_DOMAIN
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    CONF_COUNTER_ENTITIES,
    CONF_DIP_TOLERANCE_S,
    CONF_ENERGY_ENTITY,
    CONF_HYSTERESIS_W,
    CONF_MIN_DURATION_S,
    CONF_MOTION_ENTITIES,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_THRESHOLD_W,
    CONF_WRITE_INTERVAL,
    DEFAULT_DIP_TOLERANCE_S,
    DEFAULT_HYSTERESIS_W,
    DEFAULT_MIN_DURATION_S,
    DEFAULT_THRESHOLD_W,
    DEFAULT_WRITE_INTERVAL_S,
    DOMAIN,
    SUBENTRY_APPLIANCE,
)


def _sources_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_MOTION_ENTITIES): EntitySelector(
                EntitySelectorConfig(domain=BINARY_SENSOR_DOMAIN, multiple=True)
            ),
            vol.Optional(CONF_COUNTER_ENTITIES): EntitySelector(
                EntitySelectorConfig(domain=["light", "switch"], multiple=True)
            ),
        }
    )


def _number(min_v: float, max_v: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=min_v, max=max_v, step=step, mode=NumberSelectorMode.BOX, unit_of_measurement=unit
        )
    )


def _appliance_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_NAME): TextSelector(),
            vol.Required(CONF_POWER_ENTITY): EntitySelector(
                EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.POWER)
            ),
            vol.Optional(CONF_ENERGY_ENTITY): EntitySelector(
                EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.ENERGY)
            ),
            vol.Optional(CONF_PRICE_ENTITY): EntitySelector(EntitySelectorConfig(domain="sensor")),
            vol.Required(CONF_THRESHOLD_W, default=DEFAULT_THRESHOLD_W): _number(1, 5000, 1, "W"),
            vol.Required(CONF_HYSTERESIS_W, default=DEFAULT_HYSTERESIS_W): _number(0, 1000, 1, "W"),
            vol.Required(CONF_MIN_DURATION_S, default=DEFAULT_MIN_DURATION_S): _number(
                0, 3600, 10, "s"
            ),
            vol.Required(CONF_DIP_TOLERANCE_S, default=DEFAULT_DIP_TOLERANCE_S): _number(
                0, 3600, 10, "s"
            ),
        }
    )


def _clean(values: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in values.items() if v not in (None, "", [])}


class HouseStatsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="House Stats", data=_clean(user_input))
        return self.async_show_form(step_id="user", data_schema=_sources_schema())

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HouseStatsOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_APPLIANCE: ApplianceSubentryFlow}


class HouseStatsOptionsFlow(OptionsFlow):
    """Sources live in entry.data, settings in entry.options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            values = _clean(user_input)
            sources = {
                k: values[k] for k in (CONF_MOTION_ENTITIES, CONF_COUNTER_ENTITIES) if k in values
            }
            self.hass.config_entries.async_update_entry(self.config_entry, data=sources)
            return self.async_create_entry(
                data={
                    CONF_WRITE_INTERVAL: values.get(CONF_WRITE_INTERVAL, DEFAULT_WRITE_INTERVAL_S)
                }
            )
        schema = _sources_schema().extend(
            {
                vol.Required(CONF_WRITE_INTERVAL, default=DEFAULT_WRITE_INTERVAL_S): _number(
                    1, 300, 1, "s"
                )
            }
        )
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, current),
        )


class ApplianceSubentryFlow(ConfigSubentryFlow):
    """One subentry per appliance: 'Add appliance' in the integration card."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if user_input is not None:
            values = _clean(user_input)
            return self.async_create_entry(title=values[CONF_NAME], data=values)
        return self.async_show_form(step_id="user", data_schema=_appliance_schema())

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            values = _clean(user_input)
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=values[CONF_NAME], data=values
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _appliance_schema(), dict(subentry.data)
            ),
        )
