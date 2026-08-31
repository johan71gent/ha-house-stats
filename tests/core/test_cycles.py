"""CycleDetector: thresholds, dips, flicker, energy, price, restarts. ApplianceLedger."""

import json
from datetime import timedelta

import pytest

from custom_components.house_stats.core import ApplianceLedger, CycleDetector

from .conftest import BRUSSELS, run_profile, utc


def boiler_detector():
    """The heat-pump boiler from this installation: standby 3-20 W, heating 450-660 W."""
    return CycleDetector(threshold_w=100, hysteresis_w=50, min_duration_s=120)


class TestDetection:
    def test_boiler_daily_cycle(self, t0):
        d = boiler_detector()
        cycles = run_profile(
            d,
            [
                (t0, 8),  # standby
                (t0 + timedelta(minutes=10), 550),  # heating for 2 h
                (t0 + timedelta(minutes=130), 6),  # back to standby
                (t0 + timedelta(minutes=140), 6),
            ],
        )
        assert len(cycles) == 1
        c = cycles[0]
        assert c.start == t0 + timedelta(minutes=10)
        assert c.end == t0 + timedelta(minutes=130)
        assert c.duration_min == pytest.approx(120, abs=0.5)
        # no energy register: falls back to the power integral, flagged
        assert c.kwh == pytest.approx(0.550 * 2, rel=0.01)
        assert "kwh_estimated" in c.flags
        assert c.cost_eur is None

    def test_flicker_shorter_than_min_duration_is_discarded(self, t0):
        d = boiler_detector()
        cycles = run_profile(
            d,
            [
                (t0, 5),
                (t0 + timedelta(minutes=5), 500),  # 60 s spike
                (t0 + timedelta(minutes=6), 5),
                (t0 + timedelta(minutes=20), 5),
            ],
        )
        assert cycles == []
        assert not d.running

    def test_washing_machine_pause_within_tolerance_is_one_cycle(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, dip_tolerance_s=300)
        cycles = run_profile(
            d,
            [
                (t0, 2),
                (t0 + timedelta(minutes=1), 2000),  # heating phase
                (t0 + timedelta(minutes=21), 10),  # 3 min soak pause (below off level)
                (t0 + timedelta(minutes=24), 400),  # tumbling
                (t0 + timedelta(minutes=60), 8),  # done
                (t0 + timedelta(minutes=70), 8),
            ],
        )
        assert len(cycles) == 1
        assert cycles[0].start == t0 + timedelta(minutes=1)
        assert cycles[0].end == t0 + timedelta(minutes=60)

    def test_dip_longer_than_tolerance_ends_cycle_at_power_drop(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, dip_tolerance_s=300)
        cycles = run_profile(
            d,
            [
                (t0, 500),
                (t0 + timedelta(minutes=30), 10),  # drops; tolerance runs out after 5 min
                (t0 + timedelta(minutes=40), 10),
            ],
        )
        assert len(cycles) == 1
        assert cycles[0].end == t0 + timedelta(minutes=30)  # not 30+5
        assert not d.running
        # a dip that ends the cycle must not count its standby watts in the estimate
        assert cycles[0].kwh == pytest.approx(0.5 * 0.5, rel=0.01)

    def test_two_separate_cycles(self, t0):
        d = boiler_detector()
        cycles = run_profile(
            d,
            [
                (t0, 500),
                (t0 + timedelta(minutes=10), 5),
                (t0 + timedelta(minutes=30), 500),  # second start, 20 min later
                (t0 + timedelta(minutes=45), 5),
                (t0 + timedelta(minutes=55), 5),
            ],
        )
        assert len(cycles) == 2

    def test_running_property_includes_dip(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, dip_tolerance_s=300)
        d.on_power(t0, 500)
        assert d.running
        d.on_power(t0 + timedelta(minutes=3), 10)  # dip starts
        assert d.running  # still "draait" during the pause window
        d.tick(t0 + timedelta(minutes=3, seconds=301))  # tolerance expired
        assert not d.running

    def test_sample_after_long_silence_aborts_and_can_start_fresh(self, t0):
        """A sample arriving after >= stale_timeout closes the old cycle (we cannot know
        what happened in the gap) and the new sample is judged on its own."""
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=600)
        d.on_power(t0, 500)
        d.on_power(t0 + timedelta(minutes=5), 500)
        d.on_power(t0 + timedelta(minutes=30), 500)  # 25 min silent
        assert d.running
        assert d.start == t0 + timedelta(minutes=30)  # fresh cycle, old one aborted

    def test_stale_source_aborts_cycle_at_last_sample(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=600)
        d.on_power(t0, 500)
        last = t0 + timedelta(minutes=5)
        d.on_power(last, 500)
        cycle = d.tick(t0 + timedelta(minutes=20))  # silent for 15 min
        assert cycle is not None
        assert cycle.end == last
        assert "aborted" in cycle.flags
        assert not d.running

    def test_out_of_order_sample_ignored(self, t0):
        d = boiler_detector()
        d.on_power(t0 + timedelta(seconds=30), 500)
        d.on_power(t0, 5)  # older; must not end the cycle
        assert d.running


class TestEnergyAndPrice:
    def test_energy_register_delta_wins_over_integral(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_energy(t0, 100.0)
        d.on_power(t0, 999)  # wildly wrong power sensor: integral would say ~2 kWh
        d.on_power(t0 + timedelta(hours=1), 999)
        d.on_power(t0 + timedelta(hours=2), 999)
        d.on_energy(t0 + timedelta(hours=2, minutes=1), 101.1)  # register says 1.1 kWh
        d.on_power(t0 + timedelta(hours=2, minutes=1), 5)  # dip starts
        cycle = d.tick(t0 + timedelta(hours=2, minutes=7))  # tolerance expired
        assert cycle is not None
        assert cycle.end == t0 + timedelta(hours=2, minutes=1)
        assert cycle.kwh == pytest.approx(1.1)
        assert "kwh_estimated" not in cycle.flags

    def test_register_reset_mid_cycle_falls_back_to_integral(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_energy(t0, 500.0)
        d.on_power(t0, 550)
        d.on_energy(t0 + timedelta(minutes=30), 0.2)  # meter swapped
        d.on_power(t0 + timedelta(hours=1), 550)
        d.on_power(t0 + timedelta(hours=2), 5)
        cycle = d.tick(t0 + timedelta(hours=2, minutes=6))
        assert cycle.kwh == pytest.approx(1.1, rel=0.01)  # 550 W x 2 h integral
        assert "kwh_estimated" in cycle.flags

    def test_cost_is_time_weighted_price(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_energy(t0, 10.0)
        d.on_price(t0, 0.10)
        d.on_power(t0, 500)  # cycle starts; first hour at 10 ct
        d.on_price(t0 + timedelta(hours=1), 0.30)  # second hour at 30 ct
        d.on_power(t0 + timedelta(hours=1), 500)
        d.on_power(t0 + timedelta(hours=2), 5)
        d.on_energy(t0 + timedelta(hours=2), 11.0)  # 1 kWh used
        cycle = d.tick(t0 + timedelta(hours=2, minutes=6))
        assert cycle.kwh == pytest.approx(1.0)
        assert cycle.cost_eur == pytest.approx(1.0 * 0.20, rel=0.01)

    def test_price_known_before_cycle_start_counts_from_start(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_price(t0 - timedelta(hours=3), 0.25)  # hours old, still the current price
        d.on_energy(t0, 0.0)
        d.on_power(t0, 500)
        d.on_power(t0 + timedelta(hours=1), 5)
        d.on_energy(t0 + timedelta(hours=1), 0.5)
        cycle = d.tick(t0 + timedelta(hours=1, minutes=6))
        assert cycle.cost_eur == pytest.approx(0.5 * 0.25, rel=0.01)

    def test_no_price_data_means_cost_none_not_zero(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_energy(t0, 0.0)
        d.on_power(t0, 500)
        d.on_power(t0 + timedelta(hours=1), 5)
        d.on_energy(t0 + timedelta(hours=1), 0.5)
        cycle = d.tick(t0 + timedelta(hours=1, minutes=6))
        assert cycle.kwh == pytest.approx(0.5)
        assert cycle.cost_eur is None


class TestPersistence:
    def test_restart_mid_cycle_resumes_and_flags(self, t0):
        d = CycleDetector(threshold_w=100, hysteresis_w=50, stale_timeout_s=7200)
        d.on_energy(t0, 50.0)
        d.on_power(t0, 550)
        d.on_power(t0 + timedelta(minutes=30), 550)

        payload = json.loads(json.dumps(d.to_dict()))
        d2 = CycleDetector.from_dict(
            payload, threshold_w=100, hysteresis_w=50, stale_timeout_s=7200
        )
        assert d2.running
        assert d2.start == t0

        d2.on_power(t0 + timedelta(minutes=32), 550)  # HA back after 2 min
        d2.on_energy(t0 + timedelta(hours=2), 51.1)
        d2.on_power(t0 + timedelta(hours=2), 5)
        cycle = d2.tick(t0 + timedelta(hours=2, minutes=6))
        assert cycle is not None
        assert cycle.start == t0
        assert cycle.kwh == pytest.approx(1.1)  # register delta unaffected by the restart
        assert "restored" in cycle.flags

    def test_restore_idle_detector(self):
        d2 = CycleDetector.from_dict({}, threshold_w=100, hysteresis_w=50)
        assert not d2.running


class TestApplianceLedger:
    def _cycle(self, d, start, minutes=120, kwh=1.1, cost=0.25):
        from custom_components.house_stats.core import Cycle

        return Cycle(start=start, end=start + timedelta(minutes=minutes), kwh=kwh, cost_eur=cost)

    def test_month_aggregates_and_averages(self, t0):
        ledger = ApplianceLedger(tz=BRUSSELS)
        for day in range(3):  # 29, 30 and 31 August
            ledger.add(self._cycle(None, t0 - timedelta(days=day)))
        month = ledger.month(t0)
        assert month["count"] == 3
        assert month["kwh"] == pytest.approx(3.3)
        assert month["cost"] == pytest.approx(0.75)
        avg = ledger.averages()
        assert avg["avg_duration_min"] == pytest.approx(120)
        assert avg["avg_kwh"] == pytest.approx(1.1)
        assert avg["avg_cost_eur"] == pytest.approx(0.25)

    def test_month_boundary_uses_local_time(self):
        ledger = ApplianceLedger(tz=BRUSSELS)
        # 31/08 23:50 Brussels = 21:50 UTC -> August cycle
        ledger.add(self._cycle(None, utc(21, 50)))
        assert ledger.month(utc(12, 0))["count"] == 1  # still August
        assert ledger.month(utc(12, 0) + timedelta(days=1))["count"] == 0  # September

    def test_record_day_and_longest(self, t0):
        ledger = ApplianceLedger(tz=BRUSSELS)
        for i in range(4):  # 4 starts on one day (the boiler record)
            ledger.add(self._cycle(None, t0 + timedelta(hours=2 * i), minutes=30))
        ledger.add(self._cycle(None, t0 + timedelta(days=1), minutes=150))
        assert ledger.record_day == ("2026-08-31", 4)
        assert ledger.longest["duration_min"] == pytest.approx(150)

    def test_aborted_cycles_excluded_from_averages(self, t0):
        from custom_components.house_stats.core import Cycle

        ledger = ApplianceLedger(tz=BRUSSELS)
        ledger.add(self._cycle(None, t0))
        ledger.add(
            Cycle(
                start=t0, end=t0 + timedelta(minutes=5), kwh=None, cost_eur=None, flags=("aborted",)
            )
        )
        assert ledger.averages()["avg_duration_min"] == pytest.approx(120)

    def test_keeps_last_50_and_round_trips(self, t0):
        ledger = ApplianceLedger(tz=BRUSSELS)
        for i in range(60):
            ledger.add(self._cycle(None, t0 + timedelta(hours=i)))
        assert len(ledger.cycles) == 50
        payload = json.loads(json.dumps(ledger.to_dict()))
        restored = ApplianceLedger.from_dict(payload, tz=BRUSSELS)
        assert len(restored.cycles) == 50
        assert restored.month(t0)["count"] == ledger.month(t0)["count"]
        assert restored.record_day == ledger.record_day
        restored.reset()
        assert restored.month(t0)["count"] == 0
