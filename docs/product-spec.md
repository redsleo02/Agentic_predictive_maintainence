# AeroComp Connected Care: Agentic Predictive Maintenance

## 1. Vision

We monitor our customers' air compressors and read their sensor data to predict
failures. Maintenance work is then scheduled **before** the machine breaks, ideally
in a window when it isn't running anyway. AI agents turn predictions into
decisions: who goes where, when, and with which spare parts. Our limited
service staff should always be working on the jobs that matter most.

## 2. Product features → KPIs

| # | Feature | What it does | Main KPIs |
|---|---------|--------------|-----------|
| F1 | **Agentic maintenance optimization** | Ranks and dispatches service technicians by urgency (failure probability × time to failure × impact) and the customer's cost of downtime (all customers on Connected Care) | Service cost, Machine uptime, EBIT |
| F2 | **Automatic scheduling in machine downtime** | Puts jobs in windows when the machine is idle anyway (from the customer's usage plan), and respects customer blackout windows | Machine uptime, Customer satisfaction → Recurring revenue |
| F3 | **Agentic spare parts planning (Nachschubsplanung)** | Forecasts parts demand from predicted jobs, orders just in time, manages inventory, syncs with SAP | Service cost (fewer emergency shipments), EBIT (less tied-up capital), Uptime (no waiting for parts) |
| F4 | **Customer portal & notifications** | Customers see machine health, KPIs and a maintenance calendar; they confirm or reschedule proposed slots | Recurring revenue (value of the Connected Care contract), Uptime |
| F5 | **Code Red (emergency mode)** | Imminent critical failure → priority override, reserved capacity, escalation to the customer | Uptime, SLA compliance |

### Operational metrics (to measure the KPIs)
- **Uptime:** unplanned downtime hours, availability %, MTBF, share of jobs done in idle windows
- **Service cost:** travel time/km per job, technician utilization, first-time-fix rate, overtime, emergency call-outs
- **Spare parts:** stock-out rate, inventory turns, inventory value, share of emergency/express orders
- **Prediction quality:** precision/recall of failure warnings, warning lead time, RUL error
- **Commercial:** contract renewals, Connected Care subscriptions, revenue per machine

## 3. Users

| User | Interface | Main needs |
|------|-----------|------------|
| Service dispatcher / service manager | Internal | Ranked job queue, technician schedules, approve or adjust the agent's plan |
| Spare parts / inventory planner | Internal | Forecast demand, proposed orders, SAP stock levels |
| Management | Internal | KPI portfolio dashboard |
| Field technician | Internal (later: mobile) | Daily route, job details, required parts, diagnosis |
| Customer (plant / maintenance manager) | Customer portal | Machine health, uptime KPIs, maintenance calendar, block windows, accept/reschedule |

## 4. Technical flow

```
 ┌────────────────────┐   ┌──────────────────────────┐
 │ Synthetic sensors  │   │ Master data              │
 │ (simulated fleet)  │   │ machines, customers,     │
 └─────────┬──────────┘   │ contracts, technicians,  │
           │ telemetry    │ usage plans, blackouts,  │
           ▼              │ parts (SAP)              │
 ┌────────────────────┐   └────────────┬─────────────┘
 │ 1. Data processing │                │
 │ clean, resample,   │                │
 │ features, TimesNet?│                │
 └─────────┬──────────┘                │
           ▼                           │
 ┌────────────────────┐                │
 │ 2. Analysis        │                │
 │ health score, fault│                │
 │ type, P(failure),  │                │
 │ RUL (+ OpenTSLM    │                │
 │ explanation)       │                │
 └─────────┬──────────┘                │
           ▼ maintenance requirements  ▼
 ┌──────────────────────────────────────────────┐
 │ 3. Agent layer                               │
 │  • Diagnosis agent  → job + required parts   │
 │  • Planning agent   → priority + schedule    │
 │        (calls optimization solver as a tool) │
 │  • Parts agent      → stock check, orders    │
 │  • Customer agent   → notify, reschedule     │
 └──────┬──────────────────┬────────────────────┘
        ▼                  ▼
  Internal portal     Customer portal + push notifications
```

### 4.1 Synthetic data (simulator)
A simulated compressor fleet with realistic failure behavior:
- **Signals:** discharge pressure, discharge/oil temperature, ambient temperature,
  motor current/power, vibration (RMS, bearing frequency bands), oil pressure,
  pressure-dew-point (dryer), load/unload cycles, running hours, ΔP across air/oil filter.
- **Operating pattern** comes from the customer's usage schedule (shifts, weekends, holidays).
- **Failure modes** with gradual degradation and noise: bearing wear, air/oil filter
  clogging, oil degradation, inlet/minimum-pressure valve leak, motor overheating,
  cooler fouling, dryer failure. Each mode affects certain signals and needs certain parts.
- **Ground truth labels** (fault type, failure time) so we can test predictions.

### 4.2 Data processing
Data ingestion, cleaning, resampling, feature windows (rolling stats, trends, spectral
features). "TimeNet" is probably **TimesNet** (time-series model for anomaly
detection, classification and forecasting). Recommendation: start with a classical feature
pipeline + simple baselines, then test TimesNet against them.

### 4.3 Analysis
Output per machine (and per component):
`health_score`, `fault_type`, `p_failure(7d / 30d)`, `RUL estimate`, `affected_part`,
`confidence`, `explanation`.

Recommendation: compute the **numbers** (probabilities, RUL) with dedicated
time-series models, since those can be calibrated and checked against ground truth. Use
**OpenTSLM** (a time-series language model) to *explain* the signals in plain
language for technicians and customers. Keep both behind one `Analyzer`
interface so we can swap models.

### 4.4 Priority & scheduling optimization
**Priority score** (first version, tunable):
`priority = P(failure in horizon) × impact`, where
`impact = downtime cost of customer × machine criticality × (response time + repair time)`; all customers are on Connected Care, so there is no contract weight.
Code Red: `P(failure < 72h) > threshold` on a critical machine → override.

**Scheduling** is a vehicle-routing problem with time windows, solved with a
real optimization solver (e.g. OR-Tools CP-SAT / routing). The agent calls it, reads the
result, handles exceptions and explains the plan. Constraints:
- technician skills/certifications, home base / current location, working hours, absences
- travel time between sites
- maintenance duration per job type
- machine idle windows (preferred) and customer blackout windows (hard, unless Code Red + customer OK)
- part availability incl. delivery lead time
- SLA deadlines; bundle several jobs at one site into one visit
- keep some reserve capacity for emergencies

### 4.5 Spare parts planning
- Demand = parts of predicted jobs (weighted by probability and date) + baseline consumption
- Reorder logic: safety stock, reorder point, JIT ordering based on supplier lead times
- Agent proposes orders → human approves (later: automatic below a value limit)
- SAP integration: start with a **mock SAP adapter**, later SAP S/4HANA APIs (OData) for
  stock levels, purchase requisitions and goods movements

### 4.6 Customer interaction loop
1. Planning agent proposes a slot → push notification / email to customer with:
   machine, affected part, urgency, predicted duration, proposed slot
2. Customer **accepts**, or **reschedules** (picks from alternative slots that work)
3. Planning agent re-plans affected jobs and confirms
4. Customer can block time windows (days/weeks) in advance and keep their standard operating hours up to date

## 5. Interfaces

### Internal portal
- **Fleet & customers:** all machines and customers, health per machine, customer details
  (revenue, Connected Care fees, active machines, locations on a map, customer KPIs)
- **Jobs:** upcoming jobs ranked by priority (with reasoning), resolved jobs/history
- **Staff:** technician availability and schedule (calendar / Gantt + map routes)
- **Inventory:** stock levels (synced from SAP), forecast demand, proposed orders
- **KPI dashboard:** portfolio overview (uptime, service cost, revenue, EBIT drivers)
- **Agent inbox:** decisions the agents want approved, Code Red alerts

### Customer portal
- Machine inventory with health level
- Customer KPIs: uptime, availability, avoided downtime, upcoming maintenance
- Calendar: scheduled AeroComp maintenance + machine usage plan + blocked windows
- Input standard operating hours; block windows
- Notifications with accept / reschedule

## 6. Core data model (first draft)

| Entity | Key fields |
|--------|-----------|
| Customer | id, name, Connected Care contract value, response time, downtime cost/h, sites |
| Site | id, customer, address, geo location |
| Machine | id, site, model, serial, install date, running hours, criticality |
| UsageSchedule | machine, weekly operating hours, exceptions |
| BlackoutWindow | customer/site/machine, start, end, reason |
| SensorReading | machine, timestamp, signal, value (time-series store) |
| HealthAssessment | machine, timestamp, health score, fault type, p_failure, RUL, explanation |
| MaintenanceJob | machine, type, required skills, required parts, duration, priority, status, deadline, slot, technician |
| Technician | id, skills, home base, working hours, absences, current location |
| Part | sku, name, compatible models, stock, safety stock, lead time, supplier, cost |
| PurchaseOrder | part, qty, status, expected delivery, SAP reference |
| Notification | customer, job, channel, status, response |

## 7. Open questions

**Data we still need (or have to assume):**
- Maintenance duration per job type? (assume a table per fault type / service level)
- Where are the technicians and when are they available? (home bases, shift plans, skills)
- Where are the machines? (customer sites with geo coordinates)
- Connected Care response time and actual downtime cost per customer
- Real failure-mode catalogue + parts list per compressor model (BOM)
- Supplier lead times, current stock levels, SAP system/version

**Product decisions:**
- Code Red: may it override customer blackout windows? Who approves? Reserved capacity?
- How autonomous are the agents? (suggest-only → approve → automatic within limits)
- Planning horizon and how often we re-plan (daily batch + event-triggered re-plan?)
- Push channel: web push, email, SMS, mobile app?
- Planned regular service intervals (oil change etc.): include them so we can bundle them with predicted jobs?
