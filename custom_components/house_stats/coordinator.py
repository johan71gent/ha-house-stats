"""Push-mode coordinator: feeds the ledgers from source entities and fans out.

Event-driven, no polling. State writes of the entities are rate-limited (see
``entity.py``); updates that must land immediately set :attr:`force_write` for the
duration of the fan-out: a finished cycle, a running-state flip, midnight (the "today"
counters reset) and a user reset.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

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
    SAVE_DELAY_S,
    STORAGE_VERSION,
    SUBENTRY_APPLIANCE,
    TICK_INTERVAL,
)
from .core import ApplianceLedger, CycleDetector, EventRing, Fact, candidates, pick

_LOGGER = logging.getLogger(__name__)

_ENERGY_FACTORS = {"Wh": 0.001, "kWh": 1.0, "MWh": 1000.0}
_PRICE_FACTORS = {
    "EUR/kWh": 1.0,
    "€/kWh": 1.0,
    "EUR/MWh": 0.001,
    "€/MWh": 0.001,
    "ct/kWh": 0.01,
    "c€/kWh": 0.01,
    "cent/kWh": 0.01,
    "Cent/kWh": 0.01,
}


@dataclass
class ApplianceRuntime:
    """Detector + ledger + config for one appliance subentry."""

    subentry_id: str
    name: str
    power_entity: str
    energy_entity: str | None
    price_entity: str | None
    detector: CycleDetector
    ledger: ApplianceLedger
    was_running: bool = False
    sources: list[str] = field(default_factory=list)


class HouseStatsCoordinator(DataUpdateCoordinator[datetime]):
    """See module docstring. ``data`` is the timestamp of the last fan-out."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}:{entry.entry_id}",
            update_interval=None,
        )
        self.entry = entry
        self.tz = dt_util.get_default_time_zone()
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.motion: dict[str, EventRing] = {}
        self.counters: dict[str, EventRing] = {}
        self.appliances: dict[str, ApplianceRuntime] = {}
        self.display_names: dict[str, str] = {}
        self.force_write = False
        self._unsubs: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ config

    @property
    def motion_entities(self) -> list[str]:
        return list(self.entry.data.get(CONF_MOTION_ENTITIES) or [])

    @property
    def counter_entities(self) -> list[str]:
        return list(self.entry.data.get(CONF_COUNTER_ENTITIES) or [])

    @property
    def write_interval_s(self) -> float:
        return float(self.entry.options.get(CONF_WRITE_INTERVAL, DEFAULT_WRITE_INTERVAL_S))

    def _display_name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        if state is not None and state.attributes.get("friendly_name"):
            return str(state.attributes["friendly_name"])
        return entity_id.split(".", 1)[1].replace("_", " ").capitalize()

    # ------------------------------------------------------------------ lifecycle

    async def async_setup(self) -> None:
        stored = await self._store.async_load() or {}

        for entity_id in self.motion_entities:
            self.motion[entity_id] = EventRing.from_dict(
                (stored.get("motion") or {}).get(entity_id) or {}, tz=self.tz
            )
            self.display_names[entity_id] = self._display_name(entity_id)
        for entity_id in self.counter_entities:
            self.counters[entity_id] = EventRing.from_dict(
                (stored.get("counters") or {}).get(entity_id) or {}, tz=self.tz
            )
            self.display_names[entity_id] = self._display_name(entity_id)

        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_APPLIANCE:
                continue
            data = subentry.data
            saved = (stored.get("appliances") or {}).get(subentry.subentry_id) or {}
            detector_kwargs = {
                "threshold_w": float(data.get(CONF_THRESHOLD_W, DEFAULT_THRESHOLD_W)),
                "hysteresis_w": float(data.get(CONF_HYSTERESIS_W, DEFAULT_HYSTERESIS_W)),
                "min_duration_s": float(data.get(CONF_MIN_DURATION_S, DEFAULT_MIN_DURATION_S)),
                "dip_tolerance_s": float(data.get(CONF_DIP_TOLERANCE_S, DEFAULT_DIP_TOLERANCE_S)),
            }
            runtime = ApplianceRuntime(
                subentry_id=subentry.subentry_id,
                name=str(data.get(CONF_NAME) or subentry.title),
                power_entity=data[CONF_POWER_ENTITY],
                energy_entity=data.get(CONF_ENERGY_ENTITY) or None,
                price_entity=data.get(CONF_PRICE_ENTITY) or None,
                detector=CycleDetector.from_dict(saved.get("detector") or {}, **detector_kwargs),
                ledger=ApplianceLedger.from_dict(saved.get("ledger") or {}, tz=self.tz),
            )
            runtime.was_running = runtime.detector.running
            runtime.sources = [
                e for e in (runtime.power_entity, runtime.energy_entity, runtime.price_entity) if e
            ]
            self.appliances[subentry.subentry_id] = runtime

        sources = sorted(
            set(self.motion_entities)
            | set(self.counter_entities)
            | {e for rt in self.appliances.values() for e in rt.sources}
        )
        if sources:
            self._unsubs.append(
                async_track_state_change_event(self.hass, sources, self._async_state_changed)
            )
        self._unsubs.append(async_track_time_interval(self.hass, self._async_tick, TICK_INTERVAL))
        self._unsubs.append(
            async_track_time_change(self.hass, self._async_midnight, hour=0, minute=0, second=0)
        )
        self._push(force=True)

    async def async_shutdown(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self._store.async_save(self._to_store())
        await super().async_shutdown()

    # ------------------------------------------------------------------ event handlers

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        old_state = event.data["old_state"]
        if new_state is None or new_state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
            return
        now = event.time_fired
        force = False

        if entity_id in self.motion or entity_id in self.counters:
            rings = self.motion if entity_id in self.motion else self.counters
            if new_state.state == STATE_ON and (old_state is None or old_state.state != STATE_ON):
                rings[entity_id].record(now)
                self._store.async_delay_save(self._to_store, SAVE_DELAY_S)
        else:
            force = self._feed_appliances(entity_id, new_state.state, new_state.attributes, now)

        self._push(force=force)

    def _feed_appliances(self, entity_id: str, raw: str, attributes: dict, now: datetime) -> bool:
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return False
        unit = attributes.get("unit_of_measurement")
        force = False
        for runtime in self.appliances.values():
            if entity_id == runtime.power_entity:
                watts = value * (1000.0 if unit == "kW" else 1.0)
                cycle = runtime.detector.on_power(now, watts)
                if cycle is not None:
                    runtime.ledger.add(cycle)
                    _LOGGER.debug("%s: cycle finished %s", runtime.name, cycle.to_dict())
                    force = True
                    self.hass.async_create_task(self._store.async_save(self._to_store()))
                if runtime.detector.running != runtime.was_running:
                    runtime.was_running = runtime.detector.running
                    force = True
            elif entity_id == runtime.energy_entity:
                runtime.detector.on_energy(now, value * _ENERGY_FACTORS.get(unit, 1.0))
            elif entity_id == runtime.price_entity:
                runtime.detector.on_price(now, value * _PRICE_FACTORS.get(unit, 1.0))
        return force

    @callback
    def _async_tick(self, now: datetime) -> None:
        """Every 30 s: expire dip tolerances / stale cycles and refresh the entities."""
        now = dt_util.as_utc(now)
        force = False
        for runtime in self.appliances.values():
            cycle = runtime.detector.tick(now)
            if cycle is not None:
                runtime.ledger.add(cycle)
                force = True
                self.hass.async_create_task(self._store.async_save(self._to_store()))
            if runtime.detector.running != runtime.was_running:
                runtime.was_running = runtime.detector.running
                force = True
        self._push(force=force)

    @callback
    def _async_midnight(self, now: datetime) -> None:
        """The 'today' counters roll over: write the zeros immediately."""
        self._push(force=True)
        self.hass.async_create_task(self._store.async_save(self._to_store()))

    # ------------------------------------------------------------------ user actions

    async def async_reset(self, unique_ids: set[str] | None) -> None:
        """Reset counters/ledgers. ``None`` = everything of this entry; otherwise only the
        structures behind the given entity unique_ids (motion, counter or appliance)."""
        eid = self.entry.entry_id
        if unique_ids is None:
            for ring in (*self.motion.values(), *self.counters.values()):
                ring.reset()
            for runtime in self.appliances.values():
                runtime.ledger.reset()
        else:
            for uid in unique_ids:
                for source, ring in self.motion.items():
                    if uid == f"{eid}_motion_{source}":
                        ring.reset()
                for source, ring in self.counters.items():
                    if uid == f"{eid}_counter_{source}":
                        ring.reset()
                for sid, runtime in self.appliances.items():
                    if uid in (f"{eid}_{sid}_cycles", f"{eid}_{sid}_running"):
                        runtime.ledger.reset()
        self._push(force=True)
        await self._store.async_save(self._to_store())

    # ------------------------------------------------------------------ facts

    def fact_of_the_day(self, now: datetime) -> Fact | None:
        options = candidates(
            now,
            motion={self.display_names[e]: ring for e, ring in self.motion.items()},
            appliances={rt.name: rt.ledger for rt in self.appliances.values()},
            counters={self.display_names[e]: ring for e, ring in self.counters.items()},
        )
        return pick(now, self.tz, options)

    def fact_candidates(self, now: datetime) -> list[Fact]:
        return candidates(
            now,
            motion={self.display_names[e]: ring for e, ring in self.motion.items()},
            appliances={rt.name: rt.ledger for rt in self.appliances.values()},
            counters={self.display_names[e]: ring for e, ring in self.counters.items()},
        )

    # ------------------------------------------------------------------ output

    def _push(self, force: bool = False) -> None:
        self.force_write = force
        try:
            self.async_set_updated_data(dt_util.utcnow())
        finally:
            self.force_write = False

    def _to_store(self) -> dict[str, Any]:
        return {
            "motion": {e: ring.to_dict() for e, ring in self.motion.items()},
            "counters": {e: ring.to_dict() for e, ring in self.counters.items()},
            "appliances": {
                sid: {"detector": rt.detector.to_dict(), "ledger": rt.ledger.to_dict()}
                for sid, rt in self.appliances.items()
            },
        }
