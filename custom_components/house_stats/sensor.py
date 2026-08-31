"""Sensors: motion stats, switch-on counters, appliance cycles and the fact of the day.

All heavy attributes are in ``_unrecorded_attributes`` so the recorder stores only the
small state values, never the 7x24 matrices or cycle lists.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from . import HouseStatsConfigEntry
from .coordinator import HouseStatsCoordinator
from .core import EventRing
from .entity import ApplianceEntity, HouseStatsEntity

MAX_STATE_LEN = 255


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HouseStatsConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        MotionStatsSensor(coordinator, entity_id) for entity_id in coordinator.motion
    ]
    entities += [CounterStatsSensor(coordinator, entity_id) for entity_id in coordinator.counters]
    entities.append(FactOfTheDaySensor(coordinator))
    async_add_entities(entities)

    for subentry_id, runtime in coordinator.appliances.items():
        async_add_entities(
            [ApplianceCyclesSensor(coordinator, subentry_id)],
            config_subentry_id=subentry_id,
        )
        del runtime


class MotionStatsSensor(HouseStatsEntity, SensorEntity):
    """State = motions today; attributes carry the rolling-30-day picture."""

    _attr_translation_key = "motion"
    _attr_icon = "mdi:motion-sensor"
    _unrecorded_attributes = frozenset(
        {
            "per_hour",
            "per_weekday",
            "matrix",
            "busiest_hour",
            "busiest_day",
            "total_7d",
            "total_30d",
            "source",
        }
    )

    def __init__(self, coordinator: HouseStatsCoordinator, source: str) -> None:
        super().__init__(coordinator, f"motion_{source}")
        self._source = source
        self._attr_translation_placeholders = {"source": coordinator.display_names[source]}

    @property
    def _ring(self) -> EventRing:
        return self.coordinator.motion[self._source]

    @property
    def native_value(self) -> StateType:
        return self._ring.today_count(dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        ring = self._ring
        return {
            "per_hour": ring.per_hour(now),
            "per_weekday": ring.per_weekday(now),
            "matrix": ring.matrix(now),
            "busiest_hour": ring.busiest_hour(now),
            "busiest_day": ring.busiest_day(now),
            "total_7d": ring.total(now, 7),
            "total_30d": ring.total(now, 30),
            "source": self._source,
        }


class CounterStatsSensor(HouseStatsEntity, SensorEntity):
    """State = switch-ons today for one light/switch."""

    _attr_translation_key = "switch_ons"
    _attr_icon = "mdi:toggle-switch-outline"
    _unrecorded_attributes = frozenset({"per_weekday", "total_7d", "total_30d", "source"})

    def __init__(self, coordinator: HouseStatsCoordinator, source: str) -> None:
        super().__init__(coordinator, f"counter_{source}")
        self._source = source
        self._attr_translation_placeholders = {"source": coordinator.display_names[source]}

    @property
    def _ring(self) -> EventRing:
        return self.coordinator.counters[self._source]

    @property
    def native_value(self) -> StateType:
        return self._ring.today_count(dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        ring = self._ring
        return {
            "per_weekday": ring.per_weekday(now),
            "total_7d": ring.total(now, 7),
            "total_30d": ring.total(now, 30),
            "source": self._source,
        }


class ApplianceCyclesSensor(ApplianceEntity, SensorEntity):
    """State = cycles this month; attributes carry the last 50 cycles and the records."""

    _attr_translation_key = "cycles"
    _attr_icon = "mdi:counter"
    _unrecorded_attributes = frozenset(
        {
            "cycles",
            "avg_duration_min",
            "avg_kwh",
            "avg_cost_eur",
            "kwh_this_month",
            "cost_this_month",
            "longest_cycle",
            "record_day",
        }
    )

    def __init__(self, coordinator: HouseStatsCoordinator, subentry_id: str) -> None:
        runtime = coordinator.appliances[subentry_id]
        super().__init__(coordinator, subentry_id, runtime.name, "cycles")
        self._subentry_id = subentry_id

    @property
    def native_value(self) -> StateType:
        runtime = self.coordinator.appliances[self._subentry_id]
        return runtime.ledger.month(dt_util.utcnow())["count"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        runtime = self.coordinator.appliances[self._subentry_id]
        month = runtime.ledger.month(dt_util.utcnow())
        record = runtime.ledger.record_day
        return {
            "cycles": [c.to_dict() for c in runtime.ledger.cycles],
            **runtime.ledger.averages(),
            "kwh_this_month": round(month["kwh"], 3),
            "cost_this_month": round(month["cost"], 2),
            "longest_cycle": runtime.ledger.longest,
            "record_day": {"date": record[0], "count": record[1]} if record else None,
        }


class FactOfTheDaySensor(HouseStatsEntity, SensorEntity):
    """One rotating Dutch fact per day; deterministic across restarts."""

    _attr_translation_key = "fact_of_the_day"
    _attr_icon = "mdi:lightbulb-on-outline"
    _unrecorded_attributes = frozenset({"category", "all_candidates"})

    def __init__(self, coordinator: HouseStatsCoordinator) -> None:
        super().__init__(coordinator, "fact_of_the_day")

    @property
    def native_value(self) -> StateType:
        fact = self.coordinator.fact_of_the_day(dt_util.utcnow())
        if fact is None:
            return None
        return fact.text[:MAX_STATE_LEN]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        fact = self.coordinator.fact_of_the_day(now)
        return {
            "category": fact.category if fact else None,
            "all_candidates": [f.text for f in self.coordinator.fact_candidates(now)],
        }
