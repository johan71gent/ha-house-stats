"""Diagnostics: ledgers, detector state and source overview."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import HouseStatsConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HouseStatsConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    now = dt_util.utcnow()

    def source_state(entity_id: str) -> dict[str, Any] | None:
        state = hass.states.get(entity_id)
        if state is None:
            return None
        return {
            "state": state.state,
            "unit": state.attributes.get("unit_of_measurement"),
            "last_updated": state.last_updated.isoformat(),
        }

    sources = {
        entity_id: source_state(entity_id)
        for entity_id in (
            list(coordinator.motion)
            + list(coordinator.counters)
            + [e for rt in coordinator.appliances.values() for e in rt.sources]
        )
    }
    return {
        "entry": {"data": dict(entry.data), "options": dict(entry.options)},
        "subentries": {
            sid: {"title": sub.title, "data": dict(sub.data)}
            for sid, sub in entry.subentries.items()
        },
        "time_zone": str(coordinator.tz),
        "sources": sources,
        "display_names": coordinator.display_names,
        "motion": {
            entity_id: {
                "today": ring.today_count(now),
                "total_30d": ring.total(now, 30),
                "record_day": ring.record_day,
                "buckets": ring.to_dict()["buckets"],
            }
            for entity_id, ring in coordinator.motion.items()
        },
        "counters": {entity_id: ring.to_dict() for entity_id, ring in coordinator.counters.items()},
        "appliances": {
            runtime.name: {
                "running": runtime.detector.running,
                "detector": runtime.detector.to_dict(),
                "ledger": runtime.ledger.to_dict(),
            }
            for runtime in coordinator.appliances.values()
        },
        "fact_candidates": [
            {"category": f.category, "text": f.text} for f in coordinator.fact_candidates(now)
        ],
    }
