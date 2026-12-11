# AeroComp Connected Care: Agentic Predictive Maintenance

Agentic sensor interpretation for air compressors. We monitor our customers'
machines, predict failures from sensor data, and let AI agents schedule maintenance
proactively, in the machine's idle time, with the right technician and the right
spare parts on hand.

- For the presentation: [docs/demo-script.md](docs/demo-script.md)
- Product spec: [docs/product-spec.md](docs/product-spec.md), roadmap: [docs/roadmap.md](docs/roadmap.md)

**Status:** working prototype on simulated data. All eight roadmap phases are implemented.

## Architecture

![Architecture](docs/img-architecture.png)

Data (sensors, master data, customer inputs, SAP) → understand (per-machine baseline, ML
health prediction) → decide (priority and OR-Tools scheduling, spare parts planning) →
coordinate (a team of Claude agents calling these as tools, humans approve) → act (dispatcher,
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
  src/apm/agents/     Claude agents (coordinator and specialists), their tools and back-test
  src/apm/parts/      spare parts forecast, reorder policy, order proposals
  src/apm/erp/        SAP integration: adapter interface, mock SAP, sync
  src/apm/evaluation/ closed-loop comparison of maintenance strategies
  src/apm/tslm/       TimeNet export, preparation for OpenTSLM
  src/apm/api/        FastAPI backend for the portals
  tests/
web/                internal + customer portal (React + TypeScript, Vite)
docs/               product spec, roadmap, demo script, evaluation reports
```

## Quick start

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and, for the portal, Node.js 22 (or 20.19+).

If the repo sits in an iCloud-synced folder (e.g. Desktop), keep the virtual environment
outside it, otherwise Python loads very slowly:
`export UV_PROJECT_ENVIRONMENT=~/.venvs/aerocomp-apm`.

```bash
cd backend
uv sync
# the demo fleet; reset-db deletes the current data
uv run apm reset-db --reference-date 2026-12-07 --seed 2
uv run apm simulate --reference-date 2026-12-07 --seed 2   # 1 year of hourly sensor data
# for a presentation, add: --scenario pitch   (busy demo week, see docs/demo-script.md)
uv run apm assess --show-truth   # assess all machines "now", store health assessments
uv run apm plan                  # prioritise jobs, schedule the week
(cd ../web && npm install && npm run build)
uv run apm serve                 # portal on http://localhost:8000
```

The agents also need a Claude login: see [Agents](#agents-phase-4). Without one, everything
else works; only the agent features (and the customer chat) report the missing login.

Open the portal in Chrome or Edge: Safari shows job slots as "Invalid Date".

| Other commands (`uv run …`) | |
|---|---|
| `pytest` | tests (about 5 minutes, no Claude calls) |
| `apm evaluate` | back-test of the health prediction, rules vs ML |
| `apm benchmark` | 8 past weeks: optimizer vs naive dispatcher (1-2 minutes) |
| `apm evaluate-strategies` | reactive vs fixed intervals vs predictive (1-2 minutes) |
| `apm kpis` | measures the seven KPIs of the portal's KPI board (3 minutes; on the standard fleet) |
| `apm evaluate-agent` | back-test of the diagnosis agent (uses Claude) |
| `apm timenet` | export for TimeNet and OpenTSLM (needs `uv sync --extra timenet`) |

Use Postgres instead of SQLite with
`APM_DATABASE_URL=postgresql+psycopg://user:pass@host/apm` (install with `uv sync --extra postgres`).

## Demo data

All seeded companies and people are fictional; city coordinates are real.

| | |
|---|---|
| Customers | 10, all on Connected Care, with a service level that sets the response time (basic 72 h, standard 24 h, premium 8 h); 15 sites in south-west Germany (pilot service region of ~200 km) |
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

![Simulated failure signatures](docs/img-simulated-failures.png)

Key assumptions (typical screw compressor behaviour, see `simulator/machine.py` and
`simulator/profiles.py`):
- Machines run only within the customer's usage schedule (plants close over Christmas unless 24/7).
- Each failure mode has a degradation phase (days to weeks) during which specific signals drift,
  with most change near the end; symptom strength varies per event.
- Failure rates scale with running hours and machine age; calibrated to about 1.5 (1.4 to 2.0, depending on the fleet) breakdowns per machine-year without predictive maintenance, consistent with the business case's service cost assumptions.
- After a breakdown the machine is down for SLA response time + repair time.
- All 50 machines are on Connected Care (CHF 4,000 per machine and year, `apm/connected_care.py`). All amounts are in CHF.
- Sensor data includes noise, day-to-day variation, spikes and dropouts; stopped machines report no values.

## Prediction (Phase 2)

1. **Features:** for each machine and signal, an adaptive baseline predicts the normal
   value from load, room temperature and service phase. Daily features are the deviations
   (z-scores) from that baseline and their 7-day trends. The 45 days before each past
   breakdown are kept out of the baseline, so an old fault is not learned as normal.
2. **Analyzers:** a rule-based baseline (engineering thresholds) and an ML analyzer
   (gradient-boosted trees). Both output P(failure within 7 / 30 days), likely failure
   mode, remaining useful life, a health score and a plain-language explanation.
3. **Back-test** on the simulator's ground truth, see
   [docs/phase2-evaluation.md](docs/phase2-evaluation.md). Average of four simulated fleets:
   the ML analyzer warns at least 3 days ahead for 91 % of failures (81 to 97 %), about 23 days
   ahead, names the failure mode correctly for 87 % of alarms, at 0.05 false-alarm days per
   machine-month. The simple rules catch even more failures (99 %) but warn about 5 days later
   and are half as good at estimating the remaining life.

## Scheduling (Phase 3)

1. **Jobs** come from the health assessments: every machine that is down (corrective job)
   or at risk (predictive job with skill, parts and duration from the failure mode).
2. **Priority in CHF** = risk × cost of a breakdown (downtime cost × criticality ×
   (SLA response + repair time, operating hours only) + call-out) × service level weight (basic 1.0, standard 1.2,
   premium 1.5).
3. **Weekly plan** with OR-Tools: every technician-day is a route from home and back.
   Hard constraints: skills, absences, customer blackouts (Code Red may enter them, with
   customer approval), parts availability, working hours. The objective trades travel,
   overtime and Saturday premiums against production loss (if a machine has to stop
   during production) and the risk of waiting (chance of a breakdown during the
   wait × its cost). Jobs fit into machine idle windows whenever that pays off (12 to 42 % of
   predictive visits, depending on the fleet; 24/7 plants have no idle window).
4. **Benchmark** against a naive dispatcher (highest risk first, nearest technician, next
   free slot), see [docs/phase3-benchmark.md](docs/phase3-benchmark.md). Over 8 replayed
   weeks in the compact pilot region: −4 to −12 % total expected cost, depending on the
   simulated fleet. With few, nearby jobs, simple dispatching is already close to
   optimal; in an earlier, spread-out and busier setup (8 technicians across Germany) the
   optimizer saved 21 %. The value of optimization grows with network size and workload.

## Agents (Phase 4)

![Agents and approvals](docs/img-agents.png)

A team of Claude agents (Messages API with tool use). A **coordinator** (`claude-opus-5-5`)
uses the system above through tools (fleet overview, machine details, jobs, technicians,
parts, re-plan, record absences and customer blackouts, propose purchase orders, draft
customer notifications, **adjust priorities**) and writes a briefing for the dispatcher. It
delegates to specialist sub-agents (`claude-sonnet-5-5`, low effort; `APM_CLAUDE_SUBAGENT_MODEL`):

| Agent | Does | Stores |
| --- | --- | --- |
| Diagnosis | reads the corrected sensor history and service history, compares with the ML model | `agent_diagnosis`: failure mode, confidence, evidence, on-site action, customer wording |
| Parts | checks stock and lead times, runs parts planning | purchase order proposals |
| Communication | drafts customer notifications from the diagnoses | notification drafts |
| Customer assistant | chat in the customer portal, scoped to that customer | `dispatcher_request` (forwarded requests) |

- **Agentic prioritisation:** the coordinator reviews the formula ranking (risk × impact ×
  contract) against what the formula cannot see and sets a factor 0.5–2.0 with a reason
  (`priority_adjustment`). The planner applies it; jobs show "agent ×f" with the reason.
- **Event triggers:** a customer declining a slot, an SAP delivery for waiting jobs, and a
  customer request handed over by the dispatcher start the coordinator automatically in a
  background worker (`APM_AGENT_TRIGGERS=0` switches this off). `apm assess --agent` lets it
  react to a new assessment. The *Agent & approvals* page shows the live timeline of runs and
  sub-runs.

```bash
ant auth login                      # once: browser sign-in (brew install anthropics/tap/ant)
                                    # or: export ANTHROPIC_API_KEY=...
uv run apm agent weekly-plan        # plan the week, handle parts, draft notifications, brief
uv run apm agent event "Jonas Becker called in sick for Tuesday"
uv run apm agent event "Brauerei Talblick rejects Wednesday, they have a big order until Friday"
uv run apm agent ask "Why is machine 12 at the top of the list?"   # read-only
uv run apm agent diagnose 10 42     # diagnosis agent for machines 10 and 42
uv run apm assess --agent           # new assessment, then the coordinator reacts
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

### How good is the diagnosis agent?

Back-test on past machine-weeks, where the simulator knows the truth
([report](docs/agent-evaluation-retest.md), 40 cases on a fleet not used for tuning):

| | Model alone | Model + agent |
|---|---|---|
| Real alarms kept | 17 of 17 | 16 of 17 |
| Faults the model missed, found by the agent | – | 2 of 11 |
| Healthy machines confirmed | 12 of 12 | 12 of 12 |

So detection comes from the ML model. The agents add the explanation, the coordination and the
messages. [An earlier run](docs/agent-evaluation.md) showed many false alarms, which led to the
baseline fix described under Prediction.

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
| KPI board | The seven measured KPIs (today vs with Connected Care, 30-day trend), from `apm kpis`; recurring revenue and EBIT margin refer to the business case |
| Fleet & customers | Site map (worst machine per site), customer KPIs (contract value, SLA, machines at risk), machine list |
| Machine | Assessment and explanation, jobs, 21 days of hourly sensor charts |
| Jobs | Ranked job list with priority reasons, parts and slots; *Re-plan this week* |
| Schedule | Technician × day plan with absences |
| Spare parts | Stock, forecast and reorder figures per part, purchase orders, *Sync* with the mock SAP |
| Agent & approvals | Run the agent (weekly plan, event, question), approve or discard notification drafts and purchase orders, see every tool call |

Approving a notification marks it as sent (no real e-mail in the demo). The map needs
internet access for OpenStreetMap tiles.

## Customer portal (Phase 6)

Open http://localhost:8000/customer and pick a company (demo login; there is no real
authentication yet).

![Customer maintenance requests](docs/img-customer-requests.png)

- **My machines:** status in customer wording (good / needs attention / service planned /
  stopped), availability and unplanned downtime over the last 30 days, next visits, a
  banner with the yearly saving, and an assistant chat (Claude) for questions; requests to
  change a date are forwarded to the dispatcher.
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

| Demo fleet, 16 weeks, 50 machines | Reactive | Fixed intervals | Predictive |
|---|---|---|---|
| Breakdowns | 30 | 28 | **5** |
| Availability | 99.13 % | 99.19 % | **99.88 %** |
| AeroComp service cost | 57.9k CHF | 81.1k CHF | **27.8k CHF (−52 %)** |
| Total incl. customers' lost production | 1,265k CHF | 1,393k CHF | **199k CHF (−84 %)** |

The demo fleet is one of the more favourable cases for service cost, so here are four fleets:

| Predictive vs reactive | Demo fleet (seed 2) | Seed 1 | Seed 7 | Seed 42 | Average |
|---|---|---|---|---|---|
| Breakdowns | 30 → 5 | 27 → 7 | 23 → 4 | 22 → 4 | **26 → 5** |
| Service cost | −52 % | −42 % | −46 % | −52 % | **−47 %** |
| Total cost | −84 % | −70 % | −81 % | −83 % | **−79 %** |
| Visits without a fault | 8 of 33 | 0 of 21 | 5 of 27 | 1 of 19 | **14 %** |

Average per machine and year: service cost 3,450 → 1,816 CHF, breakdowns 1.66 → 0.33. The
customer portal's savings use these breakdown rates.

A breakdown repair costs 1.6x the labour and 3x the parts of the same repair done early
(troubleshooting and consequential damage), in line with the rule of thumb that unplanned
repairs cost 3-5x planned ones.

**Limits:** the data is simulated, and the simulator and the features share the same
assumptions, so real-world gains will be smaller. Fleets 1 and 2 were also used to tune the
sensor baseline.

## TimeNet and OpenTSLM

`apm timenet` exports the sensor data in [TimeNet](https://docs.timenet.ai/) format and as
training samples for the time-series language model OpenTSLM. No such model is trained or
connected yet. Details and next steps: [docs/timenet.md](docs/timenet.md).
