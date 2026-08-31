"""EventRing: buckets, rolling windows, DST days, records, persistence."""

import json
from datetime import timedelta

from custom_components.house_stats.core import EventRing

from .conftest import BRUSSELS, local, utc


def ring():
    return EventRing(tz=BRUSSELS)


def test_events_land_in_local_buckets():
    r = ring()
    # 2026-08-31 23:30 Brussels is 21:30 UTC — must count for 31/08, hour 23
    assert r.record(local(2026, 8, 31, 23, 30)) == 1
    now = local(2026, 8, 31, 23, 45)
    assert r.today_count(now) == 1
    assert r.per_hour(now)[23] == 1
    assert r.matrix(now)[0][23] == 1  # 31/08/2026 is a Monday
    # five past midnight local it is "tomorrow": today resets, totals keep it
    later = local(2026, 9, 1, 0, 5)
    assert r.today_count(later) == 0
    assert r.total(later, 7) == 1


def test_window_boundaries_7_and_30_days():
    r = ring()
    now = utc(12, 0)
    r.record(now)
    r.record(now - timedelta(days=6))  # inside 7d
    r.record(now - timedelta(days=7))  # outside 7d, inside 30d
    r.record(now - timedelta(days=29))  # inside 30d
    assert r.total(now, 7) == 2
    assert r.total(now, 30) == 4


def test_ring_prunes_beyond_30_days():
    r = ring()
    old = utc(12, 0) - timedelta(days=40)
    r.record(old)
    r.record(utc(12, 0))  # recording today prunes the 40-day-old bucket
    assert r.total(utc(12, 0), 30) == 1
    assert len(r.to_dict()["buckets"]) == 1


def test_busiest_hour_day_and_weekday():
    r = ring()
    now = utc(12, 0)
    for _ in range(3):
        r.record(utc(7, 15))  # 09:15 local, hour 9
    r.record(utc(15, 0))
    assert r.busiest_hour(now) == 9
    assert r.busiest_day(now) == "2026-08-31"
    assert r.per_weekday(now)[0] == 4  # everything on the Monday


def test_record_day_survives_window_and_reset_clears():
    r = ring()
    for _ in range(5):
        r.record(utc(10, 0) - timedelta(days=29))
    r.record(utc(10, 0))
    assert r.record_day == ("2026-08-02", 5)
    # a month later the busy day left the window, the record remains
    r.record(utc(10, 0) + timedelta(days=29))
    assert r.busiest_day(utc(10, 0) + timedelta(days=29)) != "2026-08-02"
    assert r.record_day == ("2026-08-02", 5)
    r.reset()
    assert r.record_day is None
    assert r.total(utc(10, 0), 30) == 0


def test_autumn_dst_day_collects_25_hours():
    r = ring()
    # 2026-10-25: 02:00-03:00 CEST and 02:00-03:00 CET both map to local hour 2
    r.record(local(2026, 10, 25, 2, 30, fold=0))
    r.record(local(2026, 10, 25, 2, 30, fold=1))
    now = local(2026, 10, 25, 12, 0)
    assert r.today_count(now) == 2
    assert r.per_hour(now)[2] == 2


def test_empty_ring_reads():
    r = ring()
    now = utc(9, 0)
    assert r.today_count(now) == 0
    assert r.busiest_hour(now) is None
    assert r.busiest_day(now) is None
    assert r.matrix(now) == [[0] * 24 for _ in range(7)]


def test_round_trip_persistence():
    r = ring()
    r.record(utc(6, 1))
    r.record(utc(6, 2) - timedelta(days=3))
    payload = json.loads(json.dumps(r.to_dict()))
    restored = EventRing.from_dict(payload, tz=BRUSSELS)
    now = utc(12, 0)
    assert restored.today_count(now) == r.today_count(now)
    assert restored.matrix(now) == r.matrix(now)
    assert restored.record_day == r.record_day
    assert EventRing.from_dict({}, tz=BRUSSELS).today_count(now) == 0
