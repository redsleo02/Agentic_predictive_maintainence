# AeroComp Connected Care: Agentic Predictive Maintenance

Agentic sensor interpretation for air compressors. We monitor our customers'
machines, predict failures from sensor data, and let AI agents schedule maintenance
proactively, in the machine's idle time, with the right technician and the right
spare parts on hand.

- Product spec: [docs/product-spec.md](docs/product-spec.md)
- Roadmap: [docs/roadmap.md](docs/roadmap.md)

## Repository layout

```
backend/            Python package `apm`
  src/apm/db/       data model (SQLAlchemy) and DB session
  src/apm/seed/     reference data (models, failure modes, parts) + fictional demo fleet
  src/apm/catalog.py  failure mode ↔ machine model ↔ spare part lookups
  src/apm/simulator/  synthetic telemetry with labelled failure events
  src/apm/pipeline/   telemetry -> daily health features, labels
  src/apm/analysis/   rule-based + ML analyzers, back-test, fleet assessment
  tests/
docs/               product spec and roadmap
```

Coming next: `optimizer/`, `agents/`, `api/`
inside `backend/src/apm/`, and a `web/` frontend.

## Quick start

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
cd backend
uv sync
uv run apm reset-db        # creates apm.db (SQLite) with the demo fleet
uv run apm simulate        # 1 year of hourly telemetry -> data/*.parquet + ground truth in DB
uv run apm evaluate        # back-test rule-based vs ML analyzer
uv run apm assess --show-truth   # assess all machines "now", store health assessments
uv run pytest
```

Use Postgres instead of SQLite with
`APM_DATABASE_URL=postgresql+psycopg://user:pass@host/apm` (install with `uv sync --extra postgres`).

## Demo data

All seeded companies and people are fictional; city coordinates are real.

| | |
|---|---|
| Customers | 10 (basic / standard / premium contracts), 15 sites across Germany |
| Machines | 50 compressors, 5 models (oil-injected screw 11–75 kW, oil-free 37 kW) |
| Technicians | 8, with different skills and home bases, plus absences |
| Failure modes | 8 (bearing wear, filter clogging, oil degradation, separator, inlet valve, motor, cooler, dryer) |
| Spare parts | 33 SKUs with stock, safety stock, reorder point, lead time |
| Calendars | Machine usage patterns (1-shift to 24/7) and customer blackout windows |

## Simulator

`apm simulate` generates one year of hourly sensor data for all 50 machines
(~440k rows, a few seconds) and failure events as ground truth. Failure events are
also drawn for 60 days after the simulated "now", so some machines are degrading
today and will fail soon. Those are the ones the analysis should catch.

![Simulated failure signatures](docs/img-simulated-failures.png)

Key assumptions (typical screw compressor behaviour, see `simulator/machine.py` and
`simulator/profiles.py`):
- Machines run only within the customer's usage schedule (plants close over Christmas unless 24/7).
- Each failure mode has a degradation phase (days to weeks) during which specific signals drift,
  with most change near the end; symptom strength varies per event.
- Failure rates scale with running hours and machine age (~3 failures per machine-year on average).
- After a breakdown the machine is down for SLA response time + repair time.
- Sensor data includes noise, day-to-day variation, spikes and dropouts; stopped machines report no values.

## Prediction (Phase 2)

1. **Features:** for each machine and signal, an adaptive baseline predicts the normal
   value from load, room temperature and service phase. Daily features are the deviations
   (z-scores) from that baseline and their 7-day trends.
2. **Analyzers:** a rule-based baseline (engineering thresholds) and an ML analyzer
   (gradient-boosted trees). Both output P(failure within 7 / 30 days), likely failure
   mode, remaining useful life, a health score and a plain-language explanation.
3. **Back-test** on the simulator's ground truth, see
   [docs/phase2-evaluation.md](docs/phase2-evaluation.md). Headline (one seed): the ML
   analyzer warns before 98 % of failures, median 27 days ahead, names the failure mode
   correctly 80 % of the time, at ~1.6 false-alarm days per machine-month.
