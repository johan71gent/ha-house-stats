"""FactEngine: turns the ledgers into one Dutch "weetje van de dag".

Pure functions: (ledgers, date) -> ordered candidate list -> deterministic pick.
The pick is seeded by the date alone, so a Home Assistant restart at 14:00 shows the
same fact as this morning, and tomorrow rotates to a different category first.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, tzinfo

from .cycles import ApplianceLedger
from .events import EventRing


@dataclass(frozen=True, slots=True)
class Fact:
    text: str
    category: str


_WEEKDAYS = ["maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag"]


def _ddmm(date_iso: str) -> str:
    d = date.fromisoformat(date_iso)
    return f"{d.day:02d}/{d.month:02d}"


def candidates(
    now: datetime,
    *,
    motion: dict[str, EventRing],
    appliances: dict[str, ApplianceLedger],
    counters: dict[str, EventRing],
) -> list[Fact]:
    """Build the day's candidate facts, most interesting categories first.

    Keys of the dicts are display names ("Gang", "Bowke", "Boiler", "Lamp keuken")."""
    out: list[Fact] = []

    totals_7d = {name: ring.total(now, 7) for name, ring in motion.items()}
    if totals_7d and max(totals_7d.values()) > 0:
        name = max(totals_7d, key=totals_7d.get)  # ties: first configured wins
        out.append(
            Fact(
                f"{name} was deze week de drukste plek: {totals_7d[name]} bewegingen.",
                "busiest_place",
            )
        )

    for name, ledger in appliances.items():
        if ledger.record_day is not None and ledger.record_day[1] >= 2:
            day, count = ledger.record_day
            out.append(Fact(f"{name}-record: {count} starts op {_ddmm(day)}.", "appliance_record"))

    for name, ledger in appliances.items():
        if ledger.longest is not None:
            started = datetime.fromisoformat(ledger.longest["start"])
            minutes = ledger.longest["duration_min"]
            hours, mins = divmod(round(minutes), 60)
            length = f"{hours} u {mins:02d} min" if hours else f"{mins} min"
            out.append(
                Fact(
                    f"De langste run van {name} duurde {length}"
                    f" (gestart op {started.day:02d}/{started.month:02d}).",
                    "longest_cycle",
                )
            )

    for name, ring in motion.items():
        hour = ring.busiest_hour(now)
        if hour is not None and ring.total(now, 30) >= 20:
            out.append(
                Fact(
                    f"{name} is het actiefst rond {hour:02d}:00"
                    f" ({ring.per_hour(now)[hour]} bewegingen in 30 dagen).",
                    "busiest_hour",
                )
            )

    for name, ring in motion.items():
        weekdays = ring.per_weekday(now)
        if sum(weekdays) >= 20:
            top = weekdays.index(max(weekdays))
            out.append(
                Fact(
                    f"In {name.lower() if name[0].isupper() else name} is {_WEEKDAYS[top]}"
                    f" de drukste dag van de week.",
                    "busiest_weekday",
                )
            )

    counter_7d = {name: ring.total(now, 7) for name, ring in counters.items()}
    if counter_7d and max(counter_7d.values()) > 0:
        name = max(counter_7d, key=counter_7d.get)
        out.append(
            Fact(
                f"Lampenkampioen van de week: {name} met {counter_7d[name]} schakelingen.",
                "switch_champion",
            )
        )

    for name, ledger in appliances.items():
        avg = ledger.averages()
        if avg["avg_kwh"] is not None and len(ledger.cycles) >= 5:
            cost = avg["avg_cost_eur"]
            suffix = f" (±€{cost:.2f})" if cost is not None else ""
            out.append(
                Fact(
                    f"Een gemiddelde run van {name} verbruikt {avg['avg_kwh']} kWh{suffix}.",
                    "appliance_average",
                )
            )

    return out


def pick(now: datetime, tz: tzinfo, options: list[Fact]) -> Fact | None:
    """Deterministic daily choice: same date -> same fact, consecutive days rotate."""
    if not options:
        return None
    day = now.astimezone(tz).date()
    return options[day.toordinal() % len(options)]


__all__ = ["Fact", "candidates", "pick"]
