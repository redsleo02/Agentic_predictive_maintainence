# AeroComp Connected Care: Agentic Predictive Maintenance

Agentic sensor interpretation for air compressors. We monitor our customers'
machines, predict failures from sensor data, and let AI agents schedule maintenance
proactively, in the machine's idle time, with the right technician and the right
spare parts on hand.

- Product spec: [docs/product-spec.md](docs/product-spec.md)
- Roadmap: [docs/roadmap.md](docs/roadmap.md)

## Architecture

![Architecture](docs/img-architecture.png)

Data (sensors, master data, customer inputs, SAP) → understand (per-machine baseline, ML
health prediction) → decide (priority and OR-Tools scheduling, spare parts planning) →
coordinate (Claude agent calling these as tools, humans approve) → act (dispatcher,
customer, technicians, management). Editable source: [docs/architecture.svg](docs/architecture.svg).

## Repository layout

```
backend/            Python package `apm`
  src/apm/db/       data model (SQLAlchemy) and DB session
  src/apm/seed/     reference data (models, failure modes, parts) + fictional demo fleet
  src/apm/catalog.py  failure mode ↔ machine model ↔ spare part lookups
  src/apm/simulator/  synthetic telemetry with labelled failure events
  src/apm/pipeline/   telemetry -> daily health features, labels
  src/apm/analysis/   rule-based + ML analyzers, back-test, fleet assessment
  src/apm/optimizer/  job priority, OR-Tools weekly scheduling, naive baseline, benchmark
  src/apm/agents/     maintenance coordination agent (Claude) and its tools
  src/apm/parts/      spare parts forecast, reorder policy, order proposals
  src/apm/erp/        SAP integration: adapter interface, mock SAP, sync
  src/apm/evaluation/ closed-loop comparison of maintenance strategies
  src/apm/api/        FastAPI backend for the portals
web/                internal + customer portal (React + TypeScript, Vite)
  tests/
docs/               product spec and roadmap
```

All eight phases of the [roadmap](docs/roadmap.md) are implemented. For the presentation see [docs/demo-script.md](docs/demo-script.md).

## Quick start

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and, for the portal, Node.js 22 (or 20.19+).

```bash
cd backend
uv sync
uv run apm reset-db        # creates apm.db (SQLite) with the demo fleet
uv run apm simulate        # 1 year of hourly telemetry -> data/*.parquet + ground truth in DB
uv run apm evaluate        # back-test rule-based vs ML analyzer
uv run apm assess --show-truth   # assess all machines "now", store health assessments
uv run apm plan            # prioritise jobs, schedule the week, compare with naive dispatch
uv run apm benchmark       # replay 8 past weeks: optimizer vs naive (~1-2 min)
uv run pytest
```

Use Postgres instead of SQLite with
`APM_DATABASE_URL=postgresql+psycopg://user:pass@host/apm` (install with `uv sync --extra postgres`).

## Demo data

All seeded companies and people are fictional; city coordinates are real.

| | |
|---|---|
| Customers | 10, all on Connected Care (CHF 4,000 per machine and year, 24 h response time); mostly one- and two-shift SMEs plus a few 24/7 plants; downtime cost CHF 800–4,500/h (business case: typically CHF 2,000/h); 15 sites in south-west Germany (pilot service region of ~200 km) |
| Machines | 50 compressors, 5 models (oil-injected screw 11–75 kW, oil-free 37 kW) |
| Technicians | 4 (Stuttgart, Ulm, Mannheim, Freiburg), with different skills, plus absences |
| Failure modes | 8 (bearing wear, filter clogging, oil degradation, separator, inlet valve, motor, cooler, dryer) |
| Spare parts | 33 SKUs with stock, safety stock, reorder point, lead time |
| Calendars | Machine usage patterns (1-shift to 24/7) and customer blackout windows |

## Simulator

`apm simulate` generates one year of hourly sensor data for all 50 machines
(~440k rows, a few seconds) and failure events as ground truth. Failure events are
also drawn for 60 days after the simulated "now", so some machines are degrading
today and will fail soon. Those are the ones the analysis should catch.
On top, `apm simulate` adds a scripted **demo week** (`DEMO_WEEK_FAULTS` in `seed/fleet.py`,
switch off with `--no-demo-week`): nine developing faults, including a critical 24/7 machine that
broke down on Sunday (Code Red), on one-shift plants with free afternoons, 24/5 plants that are
idle on Saturday and 24/7 plants without idle time. It gives the dispatcher a realistic busy week
(14 jobs) in which the plan matters. Replayed past weeks and the closed-loop evaluation use the
random failures only.

![Simulated failure signatures](docs/img-simulated-failures.png)

Key assumptions (typical screw compressor behaviour, see `simulator/machine.py` and
`simulator/profiles.py`):
- Machines run only within the customer's usage schedule (plants close over Christmas unless 24/7).
- Each failure mode has a degradation phase (days to weeks) during which specific signals drift,
  with most change near the end; symptom strength varies per event.
- Failure rates scale with running hours and machine age; calibrated to about 1.5 breakdowns per machine-year without predictive maintenance, consistent with the business case's service cost assumptions.
- After a breakdown the machine is down for the Connected Care response time (24 h) + repair time.
- All 50 machines are on Connected Care (CHF 4,000 per machine and year, `apm/connected_care.py`). All amounts are in CHF.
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
   analyzer warns at least 3 days ahead for all failures in the test window, median 22 days
   ahead, names the failure mode correctly 81 % of the time, at ~0.65 false-alarm days per
   machine-month.

## Scheduling (Phase 3)

1. **Jobs** come from the health assessments: every machine that is down (corrective job)
   or at risk (predictive job with skill, parts and duration from the failure mode).
2. **Priority in CHF** = risk × cost of a breakdown (downtime cost × criticality ×
   (response time + repair time) + call-out). All customers are on the same Connected Care
   contract, so no contract weights.
3. **Weekly plan** with OR-Tools: every technician-day is a route from home and back.
   Hard constraints: skills, absences, customer blackouts (Code Red may enter them, with
   customer approval), parts availability, working hours. The objective trades travel,
   overtime and Saturday premiums against production loss (if a machine has to stop
   during production) and the risk of waiting. Jobs fit into machine idle windows
   whenever that pays off.
4. **Benchmark** against a naive dispatcher (highest risk first, nearest technician, next
   free slot), see [docs/phase3-benchmark.md](docs/phase3-benchmark.md). Over 8 replayed
   weeks in the compact pilot region: −6 % total expected cost (mostly less production stop
   through idle windows). In the busier scripted demo week (11 jobs incl. a Code Red) the
   optimizer's plan costs 20 % less than naive dispatching, with a third less travel. With few, nearby jobs, simple dispatching is already close to
   optimal; in an earlier, spread-out and busier setup (8 technicians across Germany) the
   optimizer saved 21 %. The value of optimization grows with network size and workload.

## Agent (Phase 4)

A maintenance coordination agent on Claude (`claude-opus-5-5`, Messages API with tool use).
It uses the system above through tools (fleet overview, machine details, jobs, technicians,
parts, re-plan, record absences and customer blackouts, propose purchase orders, draft
customer notifications) and writes a briefing for the dispatcher.

**Demo mode (no API key):** without `ANTHROPIC_API_KEY` (or with `APM_AGENT_MODE=demo`) a
scripted agent (`agents/demo.py`) takes the model's place. The agent loop, the tools, the database
writes and the tool-call log are the real ones; only the decisions and texts are pre-defined and
filled in from the tool results. It handles the weekly plan, technician absences ("Lea Hoffmann
called in sick for Tuesday"), customers rejecting days ("Brauerei Talblick rejects Wednesday,
they have a big order until Friday"), part delays ("AIR-FILTER-AC-S22 delivery is delayed") and
questions about a machine, parts, technicians or the fleet. `APM_AGENT_MODE=live` forces the API.

```bash
export ANTHROPIC_API_KEY=...        # your Anthropic API key (optional, see demo mode)
uv run apm agent weekly-plan        # plan the week, handle parts, draft notifications, brief
uv run apm agent event "Lea Hoffmann called in sick for Tuesday"
uv run apm agent event "Brauerei Talblick rejects Wednesday, they have a big order until Friday"
uv run apm agent ask "Why is machine 12 at the top of the list?"   # read-only
uv run apm agent log                # every tool call of the last run
```

- **Human in the loop:** purchase orders are only *proposed* and customer notifications are
  only *drafted*; the agent never orders or sends anything. Code Red jobs planned inside a
  customer blackout are flagged for the customer's approval.
- **Traceability:** every run and tool call (input and result) is stored in `agent_run` /
  `agent_action`.
- **Division of labour:** the optimizer does the scheduling math; the agent decides when to
  re-plan, handles exceptions, checks parts and explains the result.
- Options: `--effort low|medium|high|xhigh` (default `medium`), `--model` or
  `APM_CLAUDE_MODEL`. Server-side refusal fallback is enabled. Tests use a scripted fake
  client, so CI makes no API calls.

## Internal portal (Phase 5)

![Portal overview](docs/img-portal-dashboard.png)

```bash
cd web && npm install && npm run build      # once, or after frontend changes
cd ../backend && uv run apm serve            # http://localhost:8000
```

For frontend development with hot reload, run `uv run apm serve` and, in `web/`,
`npm run dev` (http://localhost:5173, proxies `/api` to the backend).

| Page | What it shows |
|---|---|
| Overview | KPI tiles, fleet status, expected breakdown cost by customer, this week's plan vs naive dispatching |
| Fleet & customers | Site map (worst machine per site), customer KPIs (Connected Care fees, downtime cost, machines at risk), machine list |
| Machine | Assessment and explanation, jobs, 21 days of hourly sensor charts |
| Jobs | Ranked job list with priority reasons, parts and slots; *Re-plan this week* |
| Schedule | Technician × day plan with absences |
| Agent & approvals | Run the agent (weekly plan, event, question), approve or discard notification drafts and purchase orders, see every tool call |

Approving a notification marks it as sent (no real e-mail in the demo). The map needs
internet access for OpenStreetMap tiles.

## Customer portal (Phase 6)

Open http://localhost:8000/customer and pick a company (demo login; there is no real
authentication yet).

![Customer maintenance requests](docs/img-customer-requests.png)

- **My machines:** status in customer wording (good / needs attention / service planned /
  stopped), availability and unplanned downtime over the last 30 days, next visits, and a
  banner with the yearly saving.
- **My savings:** what Connected Care is worth to the customer: expected lost production per
  year without and with Connected Care next to the fee, the return on the fee, downtime
  avoided, availability, faults caught early (each with the downtime and lost production it
  avoids) and the saving per machine. Estimate from the closed-loop evaluation (breakdowns
  per machine-year) and the customer's own contract data (response time, operating hours,
  downtime cost per hour, criticality of each machine).

![Customer savings](docs/img-customer-savings.png)
- **Calendar & availability:** two weeks of operating hours, blocked periods and service
  visits; edit standard operating hours per machine; block or unblock periods.
- **Maintenance requests:** each proposal shows machine, work, urgency, expected duration,
  slot and technician. *Accept* confirms the job. *Suggest another date* records a binding
  block for that machine, re-plans the week and puts the new slot as a draft into the
  dispatcher's inbox.

The full loop: agent drafts → dispatcher approves (*Agent & approvals*) → customer accepts
or reschedules → re-plan → technician visit → *Mark done* (*Jobs*). Confirmed jobs are
fixed appointments for the planner. Notifications are shown in the portal; e-mail or push
delivery is not implemented.

## Spare parts & SAP (Phase 7)

![Spare parts planning](docs/img-spare-parts.png)

```bash
uv run apm parts report               # forecast and reorder figures per part
uv run apm parts plan                 # create orders (< 500 CHF auto-approved)
uv run apm sap sync                   # push approved orders, receive deliveries, pull stock
uv run apm sap sync --advance-days 14 # demo: let deliveries due in 14 days arrive
```

1. **Forecast** (8 weeks, per part): parts of planned jobs; predicted failures without a
   job yet (P(failure within 30 days) × parts of the likely failure mode, in the week of the
   predicted failure); normal wear from week 5 on, using failure rates estimated from the
   service history and each machine's planned running hours.
2. **Reorder policy** (weekly review): safety stock = 1.65 × √(demand over lead time + 1
   week) for a 95 % service level (at least the configured minimum), reorder point = demand
   over the lead time + safety stock, order up to demand over lead time + 1 week + safety
   stock. The "order by" date is when projected stock would fall below the safety stock,
   minus the lead time.
3. **Orders**: below 500 CHF approved automatically, larger ones wait in *Agent &
   approvals*. The agent can run the same planning (`plan_parts_orders`).
4. **SAP**: a mock SAP (`APM_SAP_MOCK_PATH`, default `data/sap_mock.json`) masters stock,
   turns approved orders into purchase requisitions, delivers them on the due date and books
   goods issues when a job is marked done. `erp/s4hana.py` documents the OData APIs a real
   S/4HANA connection would use.

Existing databases are upgraded automatically: new tables and columns are added on start.

## Evaluation (Phase 8)

```bash
uv run apm evaluate-strategies --report ../docs/phase8-evaluation.md \
    --chart ../docs/img-strategy-comparison.png
```

A closed-loop simulation over the last 16 weeks of the simulated year compares three
strategies on the same machines and the same developing failures: reactive (repair after
breakdown), preventive (fixed service intervals) and predictive (this system: weekly ML
assessment → optimized plan → visits; repaired machines are re-simulated so the next
assessment sees the repair). Full results and limitations:
[docs/phase8-evaluation.md](docs/phase8-evaluation.md).

![Cumulative cost by strategy](docs/img-strategy-comparison.png)

| 16 weeks, 50 machines | Reactive | Fixed intervals | Predictive |
|---|---|---|---|
| Breakdowns | 21 | 21 | **3** |
| Availability | 99.29 % | 99.29 % | **99.91 %** |
| AeroComp service cost | 38.2k CHF | 55.6k CHF | **20.0k CHF (−48 %)** |
| Total incl. customers' lost production | 1,202k CHF | 1,297k CHF | **262k CHF (−78 %)** |

A breakdown repair costs 1.6x the labour and 3x the parts of the same repair done early
(troubleshooting and consequential damage), in line with the rule of thumb that unplanned
repairs cost 3-5x planned ones. Per machine and year: service cost 2,484 → 1,298 CHF,
breakdowns 1.36 → 0.20.

Synthetic data, one seed: the simulator and the features share the same assumptions, so
real-world gains will be smaller. Most of the remaining cost of the predictive strategy comes
from visits without a matching fault (false alarms or a different fault than predicted).
