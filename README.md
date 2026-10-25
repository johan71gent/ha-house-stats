# House Stats for Home Assistant

[![Validate](https://github.com/johan71gent/ha-house-stats/actions/workflows/validate.yml/badge.svg)](https://github.com/johan71gent/ha-house-stats/actions/workflows/validate.yml)
[![Tests](https://github.com/johan71gent/ha-house-stats/actions/workflows/tests.yml/badge.svg)](https://github.com/johan71gent/ha-house-stats/actions/workflows/tests.yml)
[![HACS](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/default)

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
| M3 | Reset service, diagnostics | ✅ |
| M4 | HACS packaging, CI, card examples | ✅ |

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

## Installation

House Stats is in the HACS default store, so no custom repository is needed.

1. **HACS** → search for *House Stats* → **Download** → restart Home Assistant.
   Or open it directly:
   [![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=johan71gent&repository=ha-house-stats&category=integration)
2. *Settings → Devices & services → Add integration → "House Stats"*.
3. Add appliances via **Add appliance** on the integration card.

**Manual:** copy `custom_components/house_stats` into your `config/custom_components/` folder and restart.

Requires Home Assistant 2025.7 or newer. The brand icon and logo ship inside the integration
(`brand/` folder) and are shown from Home Assistant 2026.3 onwards.

## Service

`house_stats.reset` — resets the counters/ledgers behind the given `entity_id`(s), or everything when called without entities.

## Card examples

Motion heatmap material and cycle lists are attributes, ready for
[ApexCharts](https://github.com/RomRider/apexcharts-card) `data_generator` and markdown cards.

Motions per hour (rolling 30 days):

```yaml
type: custom:apexcharts-card
header: { show: true, title: Gang — bewegingen per uur (30 d) }
chart_type: bar
series:
  - entity: sensor.house_stats_gang_motion
    data_generator: |
      return entity.attributes.per_hour.map((v, i) => [i, v]);
```

Weekday profile of the cat 🐈:

```yaml
type: custom:apexcharts-card
header: { show: true, title: Bowke per weekdag }
chart_type: bar
series:
  - entity: sensor.house_stats_bowke_motion
    data_generator: |
      const days = ['ma','di','wo','do','vr','za','zo'];
      return entity.attributes.per_weekday.map((v, i) => [days[i], v]);
```

Boiler cycle durations (last 50):

```yaml
type: custom:apexcharts-card
header: { show: true, title: Boiler — cyclusduur }
series:
  - entity: sensor.boiler_cycles
    data_generator: |
      return entity.attributes.cycles.map(c => [new Date(c.start).getTime(), c.duration_min]);
```

Markdown summary:

```yaml
type: markdown
content: >
  💡 {{ states('sensor.house_stats_fact_of_the_day') }}


  **Boiler**: {{ states('sensor.boiler_cycles') }} runs deze maand,
  {{ state_attr('sensor.boiler_cycles', 'kwh_this_month') }} kWh
  (€ {{ state_attr('sensor.boiler_cycles', 'cost_this_month') }}).
  Record: {{ (state_attr('sensor.boiler_cycles', 'record_day') or {}).get('count') }} starts
  op {{ (state_attr('sensor.boiler_cycles', 'record_day') or {}).get('date') }}.
```

## Development

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install pytest tzdata ruff
.venv/Scripts/python -m pytest            # core tests; tests/ha skipped without HA

docker build -f Dockerfile.test -t capacity-tariff-test .   # shared test image
docker run --rm -v "${PWD}:/work" capacity-tariff-test      # full suite
```

License: MIT.
