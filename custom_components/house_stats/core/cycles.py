"""Power-based cycle detection and per-appliance bookkeeping.

Cycles are detected on the **power sensor**, never on a switch state (relays are
permanently on in this installation). The state machine:

    IDLE --P > threshold--> RUNNING --P < threshold-hysteresis--> DIP
    DIP --P > threshold (within dip tolerance)--> RUNNING          (pause, not an end)
    DIP --tolerance expired--> cycle ends at the moment the power dropped
    RUNNING/DIP --no samples for stale_timeout--> cycle ends at last sample, flag "aborted"

Runs shorter than ``min_duration_s`` are discarded (compressor flicker). Energy per cycle
prefers the energy register delta; without one (or after a register reset) the time-weighted
power integral is used and the cycle is flagged ``kwh_estimated``. Cost is
``kwh x time-weighted average price`` over the run; without usable price data it is ``None``.

``ApplianceLedger`` aggregates finished cycles: the last 50, per-month totals, the longest
cycle and the busiest day ever. All timestamps are timezone-aware; months and days follow
the configured local timezone.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, tzinfo

from .model import Cycle, as_utc, local_date, month_key

MAX_CYCLES = 50

IDLE, RUNNING, DIP = "idle", "running", "dip"


def _h(seconds: float) -> float:
    return seconds / 3600.0


def _iso(ts: datetime | None) -> str | None:
    return None if ts is None else as_utc(ts).isoformat()


def _fromiso(value: str | None) -> datetime | None:
    return None if value is None else as_utc(datetime.fromisoformat(value))


class CycleDetector:
    """Threshold/hysteresis state machine for one appliance. See module docstring."""

    def __init__(
        self,
        *,
        threshold_w: float = 100.0,
        hysteresis_w: float = 50.0,
        min_duration_s: float = 120.0,
        dip_tolerance_s: float = 300.0,
        stale_timeout_s: float = 600.0,
    ) -> None:
        self.threshold_w = threshold_w
        self.off_w = threshold_w - hysteresis_w
        self.min_duration_s = min_duration_s
        self.dip_tolerance_s = dip_tolerance_s
        self.stale_timeout_s = stale_timeout_s

        self._state = IDLE
        self._start: datetime | None = None
        self._dip_start: datetime | None = None
        self._flags: set[str] = set()

        # power integral (Wh) over the run; snapshot taken when entering a dip so a
        # cycle that ends in the dip is trimmed to the moment the power dropped
        self._int_wh = 0.0
        self._int_wh_at_dip = 0.0
        self._last_power: tuple[datetime, float] | None = None

        # energy register (kWh)
        self._kwh_last: float | None = None
        self._kwh_at_start: float | None = None

        # price (EUR/kWh), time-weighted over the run
        self._price_last: tuple[datetime, float] | None = None
        self._price_int = 0.0  # EUR/kWh x seconds
        self._price_cov_s = 0.0
        self._price_int_at_dip = 0.0
        self._price_cov_at_dip = 0.0

    # ------------------------------------------------------------------ properties

    @property
    def running(self) -> bool:
        """Live "draait nu" signal: True from cycle start until the power drops for good
        (the dip phase still counts as running)."""
        return self._state in (RUNNING, DIP)

    @property
    def start(self) -> datetime | None:
        return self._start

    # ------------------------------------------------------------------ inputs

    def on_power(self, ts: datetime, watts: float) -> Cycle | None:
        """Feed a power sample; returns a finished :class:`Cycle` when one just ended."""
        ts = as_utc(ts)
        watts = max(0.0, float(watts))
        if self._last_power is not None and ts < self._last_power[0]:
            return None  # out of order

        finished = self.tick(ts)  # stale/dip-expiry first, based on the previous sample

        self._integrate_to(ts)
        self._last_power = (ts, watts)

        if self._state == IDLE:
            if watts > self.threshold_w:
                self._begin(ts)
        elif self._state == RUNNING:
            if watts < self.off_w:
                self._state = DIP
                self._dip_start = ts
                self._int_wh_at_dip = self._int_wh
                self._price_int_at_dip = self._price_int
                self._price_cov_at_dip = self._price_cov_s
        elif self._state == DIP and watts > self.threshold_w:
            # pause over: same cycle continues
            self._state = RUNNING
            self._dip_start = None
        return finished

    def on_energy(self, ts: datetime, kwh: float) -> None:
        """Feed the cumulative energy register (kWh, total_increasing)."""
        kwh = float(kwh)
        if self._kwh_last is not None and kwh < self._kwh_last and self.running:
            # register reset mid-cycle: the delta is meaningless, fall back to the integral
            self._kwh_at_start = None
            self._flags.add("kwh_estimated")
        self._kwh_last = kwh

    def on_price(self, ts: datetime, eur_per_kwh: float) -> None:
        """Feed the current price (EUR/kWh, already unit-normalised by the caller)."""
        ts = as_utc(ts)
        self._accumulate_price_to(ts)
        self._price_last = (ts, float(eur_per_kwh))

    def tick(self, now: datetime) -> Cycle | None:
        """Time passes without a relevant sample: expire dips and stale cycles."""
        now = as_utc(now)
        if self._state == DIP:
            assert self._dip_start is not None
            if (now - self._dip_start).total_seconds() >= self.dip_tolerance_s:
                return self._close(end=self._dip_start, from_dip=True)
        if self.running and self._last_power is not None:
            last_ts = self._last_power[0]
            if (now - last_ts).total_seconds() >= self.stale_timeout_s:
                self._flags.add("aborted")
                in_dip = self._state == DIP
                return self._close(end=last_ts, from_dip=in_dip)
        return None

    # ------------------------------------------------------------------ internals

    def _begin(self, ts: datetime) -> None:
        self._state = RUNNING
        self._start = ts
        self._dip_start = None
        self._flags = set()
        self._int_wh = 0.0
        self._kwh_at_start = self._kwh_last
        self._price_int = 0.0
        self._price_cov_s = 0.0

    def _integrate_to(self, ts: datetime) -> None:
        if self.running and self._last_power is not None:
            prev_ts, prev_w = self._last_power
            self._int_wh += prev_w * _h((ts - prev_ts).total_seconds())
        self._accumulate_price_to(ts)

    def _accumulate_price_to(self, ts: datetime) -> None:
        if self.running and self._price_last is not None:
            prev_ts, prev_price = self._price_last
            base = self._start if prev_ts < self._start else prev_ts  # type: ignore[operator]
            span = (ts - base).total_seconds()
            if span > 0:
                self._price_int += prev_price * span
                self._price_cov_s += span
                self._price_last = (ts, prev_price)

    def _close(self, end: datetime, from_dip: bool) -> Cycle | None:
        assert self._start is not None
        start, flags = self._start, self._flags
        int_wh = self._int_wh_at_dip if from_dip else self._int_wh
        # the register lags the dip by at most its standby draw over the dip window: negligible
        kwh_end = self._kwh_last
        price_int = self._price_int_at_dip if from_dip else self._price_int
        price_cov = self._price_cov_at_dip if from_dip else self._price_cov_s

        self._state = IDLE
        self._start = None
        self._dip_start = None
        self._flags = set()

        duration_s = (end - start).total_seconds()
        if duration_s < self.min_duration_s:
            return None  # flicker, not a cycle

        if self._kwh_at_start is not None and kwh_end is not None:
            kwh = max(0.0, kwh_end - self._kwh_at_start)
        elif int_wh > 0:
            kwh = int_wh / 1000.0
            flags.add("kwh_estimated")
        else:
            kwh = None

        cost = None
        if kwh is not None and price_cov >= 0.5 * duration_s and price_cov > 0:
            cost = kwh * (price_int / price_cov)

        return Cycle(start=start, end=end, kwh=kwh, cost_eur=cost, flags=tuple(sorted(flags)))

    # ------------------------------------------------------------------ persistence

    def to_dict(self) -> dict:
        return {
            "state": self._state,
            "start": _iso(self._start),
            "dip_start": _iso(self._dip_start),
            "flags": sorted(self._flags),
            "int_wh": self._int_wh,
            "int_wh_at_dip": self._int_wh_at_dip,
            "last_power": [_iso(self._last_power[0]), self._last_power[1]]
            if self._last_power
            else None,
            "kwh_last": self._kwh_last,
            "kwh_at_start": self._kwh_at_start,
            "price_last": [_iso(self._price_last[0]), self._price_last[1]]
            if self._price_last
            else None,
            "price_int": self._price_int,
            "price_cov_s": self._price_cov_s,
        }

    @classmethod
    def from_dict(cls, data: dict, **kwargs) -> CycleDetector:
        d = cls(**kwargs)
        d._state = data.get("state", IDLE)
        d._start = _fromiso(data.get("start"))
        d._dip_start = _fromiso(data.get("dip_start"))
        d._flags = set(data.get("flags") or ())
        d._int_wh = float(data.get("int_wh") or 0.0)
        d._int_wh_at_dip = float(data.get("int_wh_at_dip") or 0.0)
        lp = data.get("last_power")
        d._last_power = (_fromiso(lp[0]), float(lp[1])) if lp else None  # type: ignore[arg-type]
        d._kwh_last = data.get("kwh_last")
        d._kwh_at_start = data.get("kwh_at_start")
        pl = data.get("price_last")
        d._price_last = (_fromiso(pl[0]), float(pl[1])) if pl else None  # type: ignore[arg-type]
        d._price_int = float(data.get("price_int") or 0.0)
        d._price_cov_s = float(data.get("price_cov_s") or 0.0)
        if d.running:
            d._flags.add("restored")
        if d._state == IDLE:
            d._start = None
        return d


class ApplianceLedger:
    """Finished-cycle bookkeeping for one appliance."""

    def __init__(self, *, tz: tzinfo) -> None:
        self.tz = tz
        self.cycles: deque[Cycle] = deque(maxlen=MAX_CYCLES)
        self._months: dict[str, dict] = {}  # YYYY-MM -> {count, kwh, cost}
        self._days: dict[str, int] = {}  # date_iso -> count (rolling ~60 d)
        self.longest: dict | None = None  # {start, duration_min}
        self.record_day: tuple[str, int] | None = None

    def add(self, cycle: Cycle) -> None:
        self.cycles.append(cycle)
        mk = month_key(cycle.start, self.tz)
        month = self._months.setdefault(mk, {"count": 0, "kwh": 0.0, "cost": 0.0})
        month["count"] += 1
        if cycle.kwh is not None:
            month["kwh"] += cycle.kwh
        if cycle.cost_eur is not None:
            month["cost"] += cycle.cost_eur

        day = local_date(cycle.start, self.tz).isoformat()
        self._days[day] = self._days.get(day, 0) + 1
        if self.record_day is None or self._days[day] > self.record_day[1]:
            self.record_day = (day, self._days[day])
        if len(self._days) > 60:
            for old in sorted(self._days)[:-60]:
                del self._days[old]

        if self.longest is None or cycle.duration_min > self.longest["duration_min"]:
            self.longest = {
                "start": as_utc(cycle.start).isoformat(),
                "duration_min": round(cycle.duration_min, 1),
            }
        for old_month in sorted(self._months)[:-13]:
            del self._months[old_month]

    def reset(self) -> None:
        self.cycles.clear()
        self._months.clear()
        self._days.clear()
        self.longest = None
        self.record_day = None

    # ------------------------------------------------------------------ reads

    def month(self, now: datetime) -> dict:
        return self._months.get(month_key(now, self.tz), {"count": 0, "kwh": 0.0, "cost": 0.0})

    def averages(self) -> dict:
        """Averages over the stored (non-aborted) cycles; ``None`` when unknown."""
        usable = [c for c in self.cycles if "aborted" not in c.flags]
        kwhs = [c.kwh for c in usable if c.kwh is not None]
        costs = [c.cost_eur for c in usable if c.cost_eur is not None]
        return {
            "avg_duration_min": round(sum(c.duration_min for c in usable) / len(usable), 1)
            if usable
            else None,
            "avg_kwh": round(sum(kwhs) / len(kwhs), 3) if kwhs else None,
            "avg_cost_eur": round(sum(costs) / len(costs), 3) if costs else None,
        }

    # ------------------------------------------------------------------ persistence

    def to_dict(self) -> dict:
        return {
            "cycles": [c.to_dict() for c in self.cycles],
            "months": self._months,
            "days": self._days,
            "longest": self.longest,
            "record_day": list(self.record_day) if self.record_day else None,
        }

    @classmethod
    def from_dict(cls, data: dict, *, tz: tzinfo) -> ApplianceLedger:
        ledger = cls(tz=tz)
        for item in data.get("cycles") or []:
            ledger.cycles.append(Cycle.from_dict(item))
        ledger._months = {str(k): dict(v) for k, v in (data.get("months") or {}).items()}
        ledger._days = {str(k): int(v) for k, v in (data.get("days") or {}).items()}
        ledger.longest = data.get("longest")
        rec = data.get("record_day")
        ledger.record_day = (str(rec[0]), int(rec[1])) if rec else None
        return ledger


__all__ = ["ApplianceLedger", "CycleDetector", "MAX_CYCLES"]
