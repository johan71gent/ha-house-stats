"""Shared model helpers for the House Stats calculation core.

Everything in ``core`` is plain Python: no Home Assistant imports, no wall clock.
Timestamps enter as timezone-aware ``datetime`` objects; bucketing (days, hours,
weekdays, months) happens in the configured local timezone, because "vandaag",
"drukste uur" and "deze maand" are human notions, not UTC ones.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo


def as_utc(ts: datetime) -> datetime:
    """Return ``ts`` in UTC; reject naive datetimes."""
    if ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return ts.astimezone(UTC)


def local_key(ts: datetime, tz: tzinfo) -> tuple[str, int, int]:
    """``(date_iso, hour, weekday)`` of ``ts`` in ``tz``. Monday = 0."""
    loc = as_utc(ts).astimezone(tz)
    return loc.date().isoformat(), loc.hour, loc.weekday()


def month_key(ts: datetime, tz: tzinfo) -> str:
    """``YYYY-MM`` of ``ts`` in ``tz``."""
    return as_utc(ts).astimezone(tz).strftime("%Y-%m")


def local_date(ts: datetime, tz: tzinfo) -> date:
    return as_utc(ts).astimezone(tz).date()


@dataclass(frozen=True, slots=True)
class Cycle:
    """One finished appliance run."""

    start: datetime
    """UTC start (power rose above the on-threshold)."""

    end: datetime
    """UTC end (the moment power last dropped below the off-threshold)."""

    kwh: float | None
    """Energy over the run: energy-register delta when available, else the power
    integral (flag ``kwh_estimated``); ``None`` when neither could be computed."""

    cost_eur: float | None
    """``kwh x`` time-weighted average price during the run; ``None`` without a
    usable price or kWh — never 0 for "unknown"."""

    flags: tuple[str, ...] = ()
    """Quality notes: ``kwh_estimated``, ``aborted`` (source went silent), ``restored``."""

    @property
    def duration_min(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0

    def to_dict(self) -> dict:
        return {
            "start": as_utc(self.start).isoformat(),
            "end": as_utc(self.end).isoformat(),
            "duration_min": round(self.duration_min, 1),
            "kwh": None if self.kwh is None else round(self.kwh, 3),
            "cost_eur": None if self.cost_eur is None else round(self.cost_eur, 3),
            **({"flags": list(self.flags)} if self.flags else {}),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Cycle:
        return cls(
            start=as_utc(datetime.fromisoformat(data["start"])),
            end=as_utc(datetime.fromisoformat(data["end"])),
            kwh=data.get("kwh"),
            cost_eur=data.get("cost_eur"),
            flags=tuple(data.get("flags") or ()),
        )


__all__ = ["Cycle", "as_utc", "local_date", "local_key", "month_key"]
