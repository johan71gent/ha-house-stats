# House Stats — voorstel v1

*Status: goedgekeurd, M1 in uitvoering. Datum: 31 augustus 2026. Map: `C:\Dev\gitjohan\ha_house_stats`.*

## 1. Hoe ik het zie, in één alinea

Een "gedragsgeheugen" voor het huis dat bewust **naast** de recorder leeft: de recorder bewaart hier 10 dagen en is een tijdreeksdatabank, terwijl weetjes juist **aggregaties over weken** nodig hebben (7×24-matrix, records, gemiddelde cycli). De integratie luistert event-gedreven naar de bronnen, aggregeert in een eigen HA-vrije rekenkern, persisteert alles in een eigen Store, en publiceert compacte sensoren waarvan de zware attributen **niet** in de recorder belanden. Zelfde bouwpatroon als capacity_tariff (kern + dunne HA-laag, push-coordinator, throttle), dat daar goed werkte.

## 2. Mijn feedback op de opdracht — vijf punten

1. **Per-toestel configuratie hoort in subentries, niet in één options-formulier.** HA 2026.x ondersteunt *config subentries* (zoals "Toestel toevoegen" bij bv. AI-integraties). Elk toestel wordt een subentry met eigen mini-flow (vermogen, energie, prijs, drempel, hysteresis, minduur) en eigen device. Wasmachine (REL6) en droogkast (REL5) voeg je later toe via de UI zonder de hoofdconfig aan te raken; verwijderen ruimt netjes de bijhorende entiteiten op. De hoofd-entry houdt alleen de bewegingssensors, de aan/uit-tellers en globale opties (throttle). Dit is de grootste afwijking van de letterlijke opdracht ("alles in de options flow") en mijn sterkste aanbeveling.
2. **Cyclusdetectie op vermogen: akkoord, met twee verfijningen.** (a) Kortstondige dips onder de uit-drempel (drempel − hysteresis) mogen een cyclus niet splitsen — een wasmachine pauzeert tussen fases. Ik voeg een *dip-tolerantie* toe (default 300 s onder de uit-drempel voor de cyclus echt eindigt; einde = moment van de laatste zak onder de drempel, niet het einde van de tolerantie). (b) Een cyclus die loopt bij herstart moet doorlopen: de lopende cyclusstaat gaat mee in de Store.
3. **Backfill uit de recorder: ja voor beweging en tellers, "best effort" voor cycli.** Bewegingen tellen uit 10 dagen historiek is exact (state-changes naar `on`). Cycli reconstrueren uit gesamplede vermogenshistoriek is benaderend (recorder dedupliceert en de sampling is grof); ik reconstrueer ze wél, maar markeer ze `backfilled: true` en reken er geen kWh/kost aan toe tenzij de energiesensor-historiek het toelaat. Backfill draait als achtergrondtaak ná opstart (recorder-queries mogen de startup niet blokkeren) en precies één keer (vlag in de Store).
4. **Kost = kWh × tijdgewogen gemiddelde prijs tijdens de cyclus.** Nord Pool wisselt per uur; ik sample de prijs bij elke wijziging tijdens de cyclus en weeg naar duur. Eenheden genormaliseerd (EUR/kWh vs c€/kWh via unit). Geen prijssensor of geen geldige prijs ⇒ `kost_eur: null`, nooit 0 (0 is een leugen die in maandtotalen sluipt).
5. **"Weetje van de dag" moet deterministisch zijn.** Eén feitje per dag, gekozen met een dag-seed uit de kandidatenlijst (roterend over categorieën), zodat een herstart niet halverwege de dag een ander weetje toont. Kandidaten worden gegenereerd uit de ledgers ("De gang was deze week 212× de drukste plek", "Boiler-record: 4 starts op 12/09", "Bowke was om 03:00 het actiefst 🐈"). State = de tekst; attribuut `categorie` + `alle_kandidaten` (unrecorded).

## 3. Architectuur

```mermaid
flowchart LR
  subgraph Bronnen
    M["binary_sensors beweging"]
    P["vermogen W per toestel"]
    E["energie kWh / prijs EUR-kWh (optioneel)"]
    L["lights / switches (tellers)"]
  end
  subgraph Core["core/ — pure Python, geen HA, pytest"]
    ML["MotionLedger: ring 30d x 24u per sensor"]
    CD["CycleDetector: state machine per toestel"]
    CL["CountLedger: aan/uit-tellingen"]
    FE["FactEngine: weetje-kandidaten + dag-seed"]
  end
  subgraph HA["HA-laag"]
    EV["state_change events + middernacht-tick + 60s throttle"]
    ST["Store (persistentie + eenmalige backfill-vlag)"]
    ENT["sensors + binary_sensors, _unrecorded_attributes"]
  end
  M --> EV
  P --> EV
  E --> EV
  L --> EV
  EV --> ML
  EV --> CD
  EV --> CL
  ML --> FE
  CD --> FE
  CL --> FE
  ML --> ENT
  CD --> ENT
  CL --> ENT
  FE --> ENT
  ML <--> ST
  CD <--> ST
  CL <--> ST
```

**Datamodel (kern):**
- `MotionLedger` — per sensor een ring van 30 dagen × 24 uur (ints, lokale tijd; DST-dagen hebben gewoon 23/25 gevulde uren). Daaruit afgeleid: `per_uur` (som per uur over 30 d), `per_weekdag`, `matrix` 7×24, `drukste_uur`, `drukste_dag`, `totaal_7d/30d`, vandaag-teller.
- `CycleDetector` — per toestel: IDLE → RUNNING (P > drempel) → RUNNING_DIP (P < drempel − hysteresis, tolerantieklok loopt) → einde. Cycli < minduur worden verworpen. Bij einde: duur, kWh (delta energiesensor; fallback: integraal van vermogen), tijdgewogen prijs ⇒ kost. Bewaart laatste 50 cycli + maand-aggregaten + records (`langste_cyclus`, `record_dag`).
- `CountLedger` — per teller-entiteit: vandaag / 7 d / 30 d / per weekdag (zelfde ringstructuur, lichter).
- `FactEngine` — puur: (ledgers, datum) → geordende kandidatenlijst → dag-seed kiest er één.

**Storage:** één Store per config-entry, versieveld, `async_delay_save` (~60 s) + directe save bij cycluseinde en middernacht. Grootte-inschatting: 8 bewegingssensors × 720 ints + 3 toestellen × 50 cycli ≈ enkele tientallen kB — prima voor Store.

**Recorder-bescherming:** entity-klassen krijgen `_unrecorded_attributes = frozenset({"per_uur", "per_weekdag", "matrix", "cycli", "alle_kandidaten", …})`; states zijn kleine ints/strings. Schrijf-throttle per entiteit zoals in capacity_tariff (default 60 s, optie), met **forced writes** bij: middernacht (dagteller-reset), cyclusstart/-einde ("draait nu" flipt + cyclilijst verandert), en de reset-service. Bewegingssensor-states hoeven niet real-time: de teller loopt intern per event, de state volgt binnen de throttle.

## 4. Entiteiten

| Entiteit | State | Zware attributen (unrecorded) |
|---|---|---|
| `sensor.<naam>_motion` (per bewegingssensor) | bewegingen vandaag | `per_hour[24]`, `per_weekday[7]`, `matrix[7][24]`, `busiest_hour`, `busiest_day`, `total_7d`, `total_30d` |
| `sensor.<toestel>_cycles` (per toestel) | cycli deze maand | `cycles[≤50]{start, end, duration_min, kwh, cost_eur}`, `avg_duration_min`, `avg_kwh`, `avg_cost_eur`, `kwh_this_month`, `cost_this_month`, `longest_cycle`, `record_day` |
| `binary_sensor.<toestel>_running` (per toestel) | aan/uit | live drempeldetectie (device_class `running`); flip = forced write |
| `sensor.<teller>_switch_ons` (per licht/switch) | aan-schakelingen vandaag | `total_7d`, `total_30d`, `per_weekday[7]` |
| `sensor.fact_of_the_day` | het weetje (NL-tekst) | `category`, `all_candidates` |

Alle states/attributen zo dat ApexCharts' `data_generator` en markdown-kaarten er direct mee kunnen (lijsten van ints, ISO-timestamps in cycli). Devices: één service-device voor de hoofd-entry (beweging + tellers + weetje), één device per toestel-subentry.

**Service** `huis_statistieken.reset`: `target` = entiteit(en) of niets (= alles van de entry); wist de bijhorende ledgers (met forced write). Diagnostics-download: ledger-dumps, detectorstaat per toestel, backfill-status, bronnenoverzicht.

## 5. Randgevallen die de kern-tests moeten dekken

- DST (23/25-uursdagen in de ring), middernacht- en maandovergang, `record_dag`-gelijkstand.
- Dip-tolerantie: wasmachinepauze < tolerantie = één cyclus; boiler-flikkering < minduur = geen cyclus.
- Herstart middenin een cyclus (staat uit Store hervat; kWh-delta blijft correct via opgeslagen beginstand energiemeter).
- Energiemeter-reset (teller daalt) tijdens cyclus ⇒ kWh via vermogens-integraal, vlag.
- Bron `unavailable` midden in een cyclus: > 10 min zonder data ⇒ cyclus afsluiten op laatste sample, vlag `afgebroken`.
- Prijs in c€/kWh vs EUR/kWh; ontbrekende prijs ⇒ `kost_eur: null`.
- Occupancy-sensor die "aan" blijft hangen: één beweging per `off→on`-flank, niet per seconde aan.

## 6. Bouwvolgorde

| Stap | Inhoud |
|---|---|
| **M1** | `core/` (MotionLedger, CycleDetector, CountLedger, FactEngine) + pytest tegen §5 — HA-vrij |
| **M2** | HA-laag: config flow + **toestel-subentries**, coordinator (push, throttle, forced writes), Store, alle entiteiten, `_unrecorded_attributes` |
| **M3** | Reset-service, diagnostics, NL/EN-vertalingen (geen backfill — beslist) |
| **M4** | HACS-klaar: hacs.json, workflows (hassfest/HACS/pytest), README met ApexCharts- en markdown-kaartvoorbeelden op basis van jouw entiteiten (gang, toilet, badkamer, office, kelder, garage, slaapkamer, Bowke 🐈; boiler REL1) |

Testopzet hergebruik ik integraal van capacity_tariff: kern-tests in de Windows-venv, HA-laag in het Docker-image.

## 7. Genomen beslissingen

1. **Naam in het Engels:** domain `house_stats`, titel "House Stats", map `ha_house_stats`, repo `johan71gent/ha-house-stats`. Service wordt `house_stats.reset`. **Alle sensornamen en attributen in het Engels** (aanvulling van 31/08): `per_hour`, `per_weekday`, `matrix`, `busiest_hour`, `busiest_day`, `total_7d/30d`; `cycles`, `avg_duration_min`, `avg_kwh`, `avg_cost_eur`, `kwh_this_month`, `cost_this_month`, `longest_cycle`, `record_day`; sensor "Fact of the day". Alleen de weetje-*teksten* zelf zijn NL.
2. **Subentries per toestel**: akkoord.
3. **Backfill: weggelaten** — alle tellers starten leeg vanaf installatie; M3 wordt daardoor kleiner (reset-service, diagnostics, vertalingen).
4. **Weetjes: NL-only** in v1.
5. **Aparte GitHub-repo** zodra M2 werkt, zelfde CI-recept als capacity_tariff.
