"""Shared helpers for core tests.

The core is HA-free, but it lives inside the integration package. When Home Assistant is
not installed (fast local runs on Windows) a stub package is registered so
``custom_components.house_stats.core`` imports without executing the package ``__init__``
of the HA layer (relevant from M2 on).
"""

from __future__ import annotations

import pathlib
import sys
import types
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

try:
    import homeassistant  # noqa: F401
except ImportError:  # pragma: no cover
    _pkg = "custom_components.house_stats"
    if _pkg not in sys.modules:
        _stub = types.ModuleType(_pkg)
        _stub.__path__ = [
            str(pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "house_stats")
        ]
        sys.modules[_pkg] = _stub

BRUSSELS = ZoneInfo("Europe/Brussels")


def utc(h: int, m: int = 0, s: int = 0, *, day: int = 31, month: int = 8, year: int = 2026):
    """A UTC datetime on 2026-08-31 by default."""
    return datetime(year, month, day, h, m, s, tzinfo=UTC)


def local(year: int, month: int, day: int, h: int, m: int = 0, s: int = 0, *, fold: int = 0):
    """A Europe/Brussels local datetime (``fold=1`` = second pass of the autumn-DST hour)."""
    return datetime(year, month, day, h, m, s, tzinfo=BRUSSELS, fold=fold)


def run_profile(detector, profile, step_s: int = 10):
    """Drive a detector with ``[(start_ts, watts), ...]`` segments; each segment holds its
    power until the next segment's start. Returns the finished cycles."""
    finished = []
    for i, (start, watts) in enumerate(profile[:-1]):
        end = profile[i + 1][0]
        ts = start
        while ts < end:
            cycle = detector.on_power(ts, watts)
            if cycle:
                finished.append(cycle)
            ts += timedelta(seconds=step_s)
    cycle = detector.on_power(profile[-1][0], profile[-1][1])
    if cycle:
        finished.append(cycle)
    return finished


@pytest.fixture
def t0():
    return utc(6, 0)
