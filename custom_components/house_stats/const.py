"""Constants for House Stats."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "house_stats"
STORAGE_VERSION = 1

SUBENTRY_APPLIANCE = "appliance"

# --- main entry data (sources) -------------------------------------------------
CONF_MOTION_ENTITIES = "motion_entities"
CONF_COUNTER_ENTITIES = "counter_entities"

# --- appliance subentry data ---------------------------------------------------
CONF_NAME = "name"
CONF_POWER_ENTITY = "power_entity"
CONF_ENERGY_ENTITY = "energy_entity"
CONF_PRICE_ENTITY = "price_entity"
CONF_THRESHOLD_W = "threshold_w"
CONF_HYSTERESIS_W = "hysteresis_w"
CONF_MIN_DURATION_S = "min_duration_s"
CONF_DIP_TOLERANCE_S = "dip_tolerance_s"

DEFAULT_THRESHOLD_W = 100
DEFAULT_HYSTERESIS_W = 50
DEFAULT_MIN_DURATION_S = 120
DEFAULT_DIP_TOLERANCE_S = 300

# --- options -------------------------------------------------------------------
CONF_WRITE_INTERVAL = "write_interval_s"
DEFAULT_WRITE_INTERVAL_S = 60

# --- runtime -------------------------------------------------------------------
TICK_INTERVAL = timedelta(seconds=30)
"""Detector tick: expires dip tolerances and stale cycles without samples."""

SAVE_DELAY_S = 60
"""Debounce for persisting the ledgers to storage."""
