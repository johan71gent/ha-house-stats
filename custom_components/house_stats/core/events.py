"""EventRing: a rolling 30-day x 24-hour counter, the backbone of motion and switch stats.

One ring per source entity. Every event lands in the bucket ``[local date][local hour]``.
DST needs no special casing: on the 23-hour spring day one bucket simply stays empty, on
the 25-hour autumn day the repeated local hour collects both passes — exactly what a human
reading "bewegingen om 2 uur 's nachts" expects.

Derived views (``per_uur``, ``per_weekdag``, 7x24 ``matrix``, busiest hour/day, totals)
are computed over the window ending *today* and are pure functions of the ring.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, tzinfo

from .model import as_utc, local_key

DAYS = 30
"""Rolling window length in days (today included)."""


class EventRing:
    """Rolling per-hour event counts for one source. See module docstring."""

    def __init__(self, *, tz: tzinfo, days: int = DAYS) -> None:
        self.tz = tz
        self.days = days
        self._buckets: dict[str, list[int]] = {}  # date_iso -> 24 hourly counts
        self.record_day: tuple[str, int] | None = None
        """All-time busiest day ``(date_iso, count)`` — survives the rolling window."""

    # ------------------------------------------------------------------ writes

    def record(self, ts: datetime) -> int:
        """Count one event; returns the new total for that local day."""
        day, hour, _ = local_key(ts, self.tz)
        bucket = self._buckets.setdefault(day, [0] * 24)
        bucket[hour] += 1
        total = sum(bucket)
        if self.record_day is None or total > self.record_day[1]:
            self.record_day = (day, total)
        self._prune(day)
        return total

    def reset(self) -> None:
        self._buckets.clear()
        self.record_day = None

    def _prune(self, newest_day_iso: str) -> None:
        cutoff = (date.fromisoformat(newest_day_iso) - timedelta(days=self.days - 1)).isoformat()
        for day in [d for d in self._buckets if d < cutoff]:
            del self._buckets[day]

    # ------------------------------------------------------------------ reads

    def _window(self, now: datetime, days: int) -> list[list[int]]:
        end = as_utc(now).astimezone(self.tz).date()
        out = []
        for offset in range(days):
            day = (end - timedelta(days=offset)).isoformat()
            if day in self._buckets:
                out.append(self._buckets[day])
        return out

    def today_count(self, now: datetime) -> int:
        day, _, _ = local_key(now, self.tz)
        return sum(self._buckets.get(day, ()))

    def total(self, now: datetime, days: int) -> int:
        return sum(sum(b) for b in self._window(now, days))

    def per_hour(self, now: datetime) -> list[int]:
        """24 sums over the rolling window."""
        out = [0] * 24
        for bucket in self._window(now, self.days):
            for hour, count in enumerate(bucket):
                out[hour] += count
        return out

    def matrix(self, now: datetime) -> list[list[int]]:
        """7 x 24 (weekday x hour) sums over the rolling window; Monday = row 0."""
        out = [[0] * 24 for _ in range(7)]
        end = as_utc(now).astimezone(self.tz).date()
        for offset in range(self.days):
            day = end - timedelta(days=offset)
            bucket = self._buckets.get(day.isoformat())
            if bucket:
                row = out[day.weekday()]
                for hour, count in enumerate(bucket):
                    row[hour] += count
        return out

    def per_weekday(self, now: datetime) -> list[int]:
        return [sum(row) for row in self.matrix(now)]

    def busiest_hour(self, now: datetime) -> int | None:
        per_hour = self.per_hour(now)
        peak = max(per_hour)
        return per_hour.index(peak) if peak else None

    def busiest_day(self, now: datetime) -> str | None:
        """Date (ISO) with the highest count inside the rolling window."""
        end = as_utc(now).astimezone(self.tz).date()
        best: tuple[int, str] | None = None
        for offset in range(self.days):
            day = (end - timedelta(days=offset)).isoformat()
            count = sum(self._buckets.get(day, ()))
            if count and (best is None or count > best[0]):
                best = (count, day)
        return best[1] if best else None

    # ------------------------------------------------------------------ persistence

    def to_dict(self) -> dict:
        return {
            "buckets": self._buckets,
            "record_day": list(self.record_day) if self.record_day else None,
        }

    @classmethod
    def from_dict(cls, data: dict, *, tz: tzinfo, days: int = DAYS) -> EventRing:
        ring = cls(tz=tz, days=days)
        for day, bucket in (data.get("buckets") or {}).items():
            if isinstance(bucket, list) and len(bucket) == 24:
                ring._buckets[str(day)] = [int(v) for v in bucket]
        rec = data.get("record_day")
        if rec:
            ring.record_day = (str(rec[0]), int(rec[1]))
        return ring


__all__ = ["DAYS", "EventRing"]
