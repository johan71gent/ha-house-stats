# House Stats for Home Assistant

Fun behavioural statistics of the house ("weetjes"): motion patterns per sensor
(rolling 30-day hour/weekday matrices), per-appliance run cycles detected on the
**power sensor** (duration, kWh, cost), switch-on counters and a rotating Dutch
"fact of the day". Everything lives in its own storage — independent of the recorder
retention — and the heavy attributes stay out of the recorder database.

Design document: [`docs/VOORSTEL.md`](docs/VOORSTEL.md) (Dutch).

## Status

| Milestone | Content | Status |
|---|---|---|
| M1 | HA-free calculation core + pytest | ✅ |
| M2 | Config flow with appliance **subentries**, coordinator, storage, entities | ✅ |
| M3 | Reset service, diagnostics, polish | ⏳ |
| M4 | HACS packaging, CI, card examples | ⏳ |

## Configuration

- **Main entry**: motion sensors (binary_sensors) and on/off counters (lights/switches).
  Options: update interval of the statistics (default 60 s; cycle flips and midnight
  always write immediately).
- **Appliances**: "Add appliance" on the integration card — per appliance a power sensor
  (required), optional energy (kWh) and price (EUR/kWh) sensors, threshold (default 100 W),
  hysteresis (50 W), minimum cycle duration (120 s) and dip tolerance (300 s, keeps
  washing-machine pauses inside one cycle).

## Entities

| Entity | State | Attributes (all excluded from the recorder) |
|---|---|---|
| `sensor.<name>_motion` | motions today | `per_hour[24]`, `per_weekday[7]`, `matrix[7][24]`, `busiest_hour`, `busiest_day`, `total_7d`, `total_30d` |
| `sensor.<name>_switch_ons` | switch-ons today | `per_weekday`, `total_7d`, `total_30d` |
| `sensor.<appliance>_cycles` | cycles this month | `cycles[≤50]{start,end,duration_min,kwh,cost_eur}`, `avg_*`, `kwh_this_month`, `cost_this_month`, `longest_cycle`, `record_day` |
| `binary_sensor.<appliance>_running` | running now | `cycle_start` |
| `sensor.house_stats_fact_of_the_day` | the fact (Dutch) | `category`, `all_candidates` |

## Development

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install pytest tzdata ruff
.venv/Scripts/python -m pytest            # core tests; tests/ha skipped without HA

docker build -f Dockerfile.test -t capacity-tariff-test .   # shared test image
docker run --rm -v "${PWD}:/work" capacity-tariff-test      # full suite
```

License: MIT.
