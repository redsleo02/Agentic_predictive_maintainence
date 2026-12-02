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
  tests/
docs/               product spec and roadmap
```

Coming next: `simulator/`, `pipeline/`, `analysis/`, `optimizer/`, `agents/`, `api/`
inside `backend/src/apm/`, and a `web/` frontend.

## Quick start

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
cd backend
uv sync
uv run apm reset-db        # creates apm.db (SQLite) with the demo fleet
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
