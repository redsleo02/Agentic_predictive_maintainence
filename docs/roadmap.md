# Roadmap

Approach: build a **thin end-to-end slice first** (simulated fleet → prediction →
prioritized schedule → dashboard), then add depth to each module.

## Proposed tech stack (to confirm)

| Layer | Proposal | Why |
|-------|----------|-----|
| Backend / ML | Python, FastAPI, pandas, scikit-learn / PyTorch | Standard for time-series ML; OpenTSLM is Python |
| Optimization | Google OR-Tools (routing + CP-SAT) | Free, strong at routing with time windows |
| Agents | LLM with tool calling (agent calls solver, DB, notifications as tools) | Agents handle decisions, exceptions and explanations; the solver does the math |
| Data | PostgreSQL + TimescaleDB (SQLite/Parquet for the first prototype) | Time-series + relational data in one place |
| Frontend | React + TypeScript (Vite), Leaflet map, hand-built SVG charts | One codebase for internal and customer portal; served by the API |
| Integration | SAP adapter interface: mock SAP (JSON file) now, S/4HANA OData later | Unblocks development without SAP access |
| Dev | Monorepo, Docker Compose, GitHub Actions CI | Easy to run locally and in demos |

## Phases

### Phase 0: Foundations (≈ 1 week)
- [x] Confirm stack, scope and demo goal (demo first, proposed stack)
- [x] Repo layout: Python package `backend/src/apm/` (modules per phase), `web/` later
- [x] Data model + DB schema (see spec §6), SQLite for the prototype, Postgres-ready
- [x] Seed data: 10 customers, 50 machines, 4 technicians, 33 parts, 8 failure modes, calendars
- [x] CI (ruff + pytest)
- [x] LLM provider for the agent layer: Claude

### Phase 1: Synthetic fleet simulator ✅
- [x] Physics-lite compressor model: signals depend on load, usage schedule, season, service interval
- [x] Failure-mode library: degradation curves → affected signals (`simulator/profiles.py`), applicable modes per model
- [x] Realistic messiness: event severity varies, day-to-day variation, sensor noise, spikes, dropouts
- [x] Historical data (Parquet, hourly, 1 year) + ground-truth events (`simulated_failure`), incl. machines degrading at "now"
- [x] Interventions: an event repaired before failure avoids the breakdown (used to evaluate strategies in Phase 3/8)
- [ ] Later: live stream mode for the demo

### Phase 2: Processing & analysis ✅
- [x] Daily features: adaptive per-machine baseline (load, ambient, service phase), residual z-scores, 7-day trends, pressure instability, fault state
- [x] Rule-based analyzer (engineering thresholds) and ML analyzer (gradient boosting): P(failure 7d/30d), failure mode, RUL, health score, explanation
- [x] Time-split back-test against ground truth → [phase2-evaluation.md](phase2-evaluation.md)
- [x] `apm assess`: fleet assessment at "now" → `health_assessment` table (input for Phase 3)
- [x] Back-test over several simulated fleets (README)
- [x] Past faults kept out of the sensor baseline (removed most false alarms)
- [x] TimeNet export and OpenTSLM training samples → [timenet.md](timenet.md)
- [ ] OpenTSLM: train a model and connect it

### Phase 3: Priority & scheduling optimizer ✅
- [x] Priority in CHF: risk × breakdown cost (downtime cost × criticality × SLA + repair time) × contract weight
- [x] Job generator: assessment → job (skill, parts, duration, predicted failure date); corrective jobs for machines that are down
- [x] Parts reserved by priority; missing parts delay the earliest date by the lead time
- [x] OR-Tools routing over technician shifts (Mon–Sat): skills, travel, absences, blackouts, overtime, Saturday premium
- [x] Idle windows vs production stop as an economic trade-off (two job variants)
- [x] Code Red: may enter customer blackouts, flagged for customer approval
- [x] `apm plan` stores `maintenance_job` + `job_part`; `apm benchmark` replays past weeks → [phase3-benchmark.md](phase3-benchmark.md)
- [ ] Later: multi-day repairs / overnight stays, bundling with regular service intervals, evening shifts

### Phase 4: Agent layer (Claude) ✅
- [x] Tools: fleet overview, machine details, jobs, technicians, parts, run planner, record absence / customer blackout, propose purchase order, draft customer notification
- [x] Specialist sub-agents: diagnosis, parts, communication; customer chat assistant
- [x] Agentic priorities: the coordinator adjusts the formula ranking, with a reason
- [x] Event triggers: customer declines, parts delivered, customer request
- [x] Back-test of the diagnosis agent → [agent-evaluation-retest.md](agent-evaluation-retest.md)
- [x] Approvals in the portal
- [x] One coordinator agent (Claude Opus 5.5) with three entry points: `weekly-plan`, `event`, `ask` (read-only)
- [x] Human in the loop: purchase orders are created as *proposed*, notifications as *drafts*; Code Red blackout exceptions flagged
- [x] Full decision log: every agent run and tool call stored (`agent_run`, `agent_action`, `apm agent log`)
- [x] Offline tests with a scripted fake client (no API cost in CI)
- [ ] Later: evaluation of the coordinator's decisions on scripted scenarios

### Phase 5: Internal portal ✅
- [x] FastAPI backend (`apm serve`): summary, machines, telemetry, customers, jobs, schedule, parts, inbox, re-plan, agent runs
- [x] React + TypeScript frontend (Vite; served by FastAPI after `npm run build`, one process) instead of Next.js: simpler to run
- [x] Overview: KPI tiles, fleet status, breakdown cost by customer, plan vs naive dispatching
- [x] Fleet & customers: site map, customer KPIs, machine list; machine page with assessment, jobs and 21 days of sensor charts
- [x] Ranked job list with re-plan button; technician week schedule
- [x] Agent & approvals: run the agent (weekly plan / event / question), approve or discard notification drafts and purchase orders, inspect tool calls
- [ ] Later: authentication / roles, live updates

### Phase 6: Customer portal & notifications ✅
- [x] Customer overview: machine status in customer wording, availability and unplanned downtime (30 days), next visits
- [x] Calendar (2 weeks): operating hours, blocked periods, service visits; edit standard operating hours; block / unblock periods
- [x] Maintenance requests: accept → job confirmed; suggest another date → binding block for that machine, automatic re-plan, new draft for the dispatcher
- [x] Job lifecycle proposed → scheduled → confirmed → done (*Mark done* in the internal portal)
- [x] Planner keeps confirmed jobs as fixed appointments; re-planning keeps unchanged jobs so sent notifications stay valid
- [ ] Later: real authentication per customer user, e-mail / web push delivery, custom operating hours per weekday

### Phase 7: Spare parts planning & SAP ✅
- [x] Weekly demand forecast (8 weeks) per part: planned jobs, predicted failures (P(failure) × parts at the predicted date), normal wear (failure rates estimated from service history × planned running hours)
- [x] Reorder policy: safety stock for 95 % service level, reorder point, order-up-to level, just-in-time "order by" date
- [x] Automatic order proposals; orders below 500 CHF auto-approved, larger ones to the approvals inbox; agent tool `plan_parts_orders`
- [x] Mock SAP adapter (stock master, purchase requisitions, deliveries, goods issues) + sync; documented S/4HANA OData stub
- [x] Parts consumed when a job is marked done; jobs waiting for parts become available after delivery
- [x] Spare parts page in the internal portal
- [x] Lightweight schema migration (missing columns are added on start)

### Phase 8: Evaluation & demo ✅
- [x] Closed-loop simulation over 16 weeks: reactive vs fixed service intervals vs predictive (this system), same fleet and failures, re-simulated telemetry after repairs
- [x] One cost model: lost production, call-outs, labour, travel, overtime, parts → [phase8-evaluation.md](phase8-evaluation.md)
- [x] KPI mapping (uptime, service cost, customer value / EBIT, recurring revenue) and limitations
- [x] Demo script for the presentation → [demo-script.md](demo-script.md)
- [x] Four simulated fleets (README)
- [ ] Later: retraining during the window, on-site diagnosis of other faults

## MVP demo slice (what to build first)
1. Simulator with 3 failure modes (bearing wear, filter clogging, oil degradation)
2. Rule/ML health score + P(failure)
3. Priority ranking + OR-Tools schedule for one week
4. One internal page: ranked jobs + technician schedule + fleet health
5. One customer page: machine health + calendar with accept/reschedule

## Open decisions
1. **Real data:** AeroComp model range, failure catalogue / BOM, contract tiers, technician base data (seed data is placeholder)
