"""FactEngine: candidate generation and the deterministic daily pick."""

from datetime import timedelta

from custom_components.house_stats.core import (
    ApplianceLedger,
    Cycle,
    CycleDetector,
    EventRing,
    candidates,
    pick,
)

from .conftest import BRUSSELS, run_profile, utc


def _busy_ring(now, events_per_day=10, days=7):
    ring = EventRing(tz=BRUSSELS)
    for day in range(days):
        for i in range(events_per_day):
            ring.record(now - timedelta(days=day, minutes=i))
    return ring


def _boiler_ledger(now):
    ledger = ApplianceLedger(tz=BRUSSELS)
    for i in range(6):
        start = now - timedelta(days=i)
        ledger.add(
            Cycle(start=start, end=start + timedelta(minutes=110 + i), kwh=1.1, cost_eur=0.25)
        )
    # record day: 4 starts on one day
    for hour in range(4):
        start = now - timedelta(days=10) + timedelta(hours=2 * hour)
        ledger.add(Cycle(start=start, end=start + timedelta(minutes=30), kwh=0.4, cost_eur=None))
    return ledger


def test_candidates_cover_the_expected_categories():
    now = utc(12, 0)
    facts = candidates(
        now,
        motion={"Gang": _busy_ring(now, 12), "Bowke": _busy_ring(now, 3)},
        appliances={"Boiler": _boiler_ledger(now)},
        counters={"Lamp keuken": _busy_ring(now, 5)},
    )
    by_category = {f.category for f in facts}
    assert {
        "busiest_place",
        "appliance_record",
        "longest_cycle",
        "busiest_hour",
        "busiest_weekday",
        "switch_champion",
        "appliance_average",
    } <= by_category
    busiest = next(f for f in facts if f.category == "busiest_place")
    assert "Gang" in busiest.text and "84" in busiest.text  # 12/day x 7
    record = next(f for f in facts if f.category == "appliance_record")
    assert "Boiler" in record.text and "4 starts" in record.text


def test_quiet_house_produces_no_noise_facts():
    now = utc(12, 0)
    facts = candidates(
        now,
        motion={"Gang": EventRing(tz=BRUSSELS)},
        appliances={"Boiler": ApplianceLedger(tz=BRUSSELS)},
        counters={},
    )
    assert facts == []
    assert pick(now, BRUSSELS, facts) is None


def test_pick_is_deterministic_per_day_and_rotates():
    now = utc(12, 0)
    facts = candidates(
        now,
        motion={"Gang": _busy_ring(now, 12)},
        appliances={"Boiler": _boiler_ledger(now)},
        counters={},
    )
    assert len(facts) >= 3
    today_1 = pick(utc(8, 0), BRUSSELS, facts)
    today_2 = pick(utc(21, 30), BRUSSELS, facts)  # restart later the same day
    assert today_1 == today_2
    tomorrow = pick(utc(8, 0) + timedelta(days=1), BRUSSELS, facts)
    assert tomorrow != today_1


def test_end_to_end_boiler_week_feeds_a_record_fact(t0):
    """Detector -> ledger -> fact, using the realistic boiler profile."""
    detector = CycleDetector(threshold_w=100, hysteresis_w=50)
    ledger = ApplianceLedger(tz=BRUSSELS)
    for day in range(3):
        base = t0 + timedelta(days=day)
        for cycle in run_profile(
            detector,
            [
                (base, 8),
                (base + timedelta(minutes=10), 550),
                (base + timedelta(minutes=130), 6),
                (base + timedelta(minutes=140), 6),
            ],
            step_s=60,
        ):
            ledger.add(cycle)
    now = t0 + timedelta(days=3)
    assert len(ledger.cycles) == 3  # spread over the Aug/Sep boundary
    facts = candidates(now, motion={}, appliances={"Boiler": ledger}, counters={})
    longest = next(f for f in facts if f.category == "longest_cycle")
    assert "2 u 00 min" in longest.text
