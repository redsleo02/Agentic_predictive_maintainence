# Demo script (about 12 minutes)

A walk-through of AeroComp Connected Care for the project presentation: from sensor data to
a planned, confirmed and completed maintenance job, then the business result.

## Before the presentation (once, ~5 minutes)

```bash
cd web && npm install && npm run build && cd ../backend
uv sync
uv run apm reset-db                 # fictional fleet: 10 customers, 50 compressors, 4 technicians
uv run apm simulate                 # one year of hourly sensor data with failures + demo week
uv run apm assess                   # ML health assessment of every machine
uv run apm plan                     # this week's schedule
uv run apm evaluate-strategies --report ../docs/phase8-evaluation.md \
    --chart ../docs/img-strategy-comparison.png   # ~1-2 minutes
# without ANTHROPIC_API_KEY the agent runs in demo mode (scripted, real tools)
uv run apm serve                    # http://localhost:8000
```

Tip: run `uv run apm agent weekly-plan` once beforehand as a backup, so a finished agent
run with its briefing and tool calls is already in *Agent & approvals* if the network or API
is slow during the talk.

## 1. The problem (1 min, slide)

Compressors break down without warning; downtime costs customers thousands of euros per
hour; AeroComp's service team works reactively with emergency call-outs and overtime.

## 2. From sensors to a diagnosis (2 min)

- *Overview*: fleet status, machines at risk, expected cost of this week's plan vs naive
  dispatching (about 20 % less: idle windows on one-shift plants, less travel).
- *Fleet & customers* → click the top machine at risk: the explanation ("pressure drop
  across air intake filter 8σ above normal, trend +0.7σ/day, estimated failure in ~11
  days") and the sensor charts where the rising filter pressure drop is visible.
- Say: the model learns each machine's normal behaviour (load, temperature, season) and
  flags deviations; back-test: every failure in the test window warned at least 3 days ahead, median 22 days ahead
  (`docs/phase2-evaluation.md`).

## 3. From diagnosis to a plan (2 min)

- *Jobs*: ranked by expected cost (risk × cost of a breakdown for this customer), each with
  its reason. This week: 11 jobs, including a Code Red (Rheinpharm, machine 12 stopped on Sunday).
- *Schedule*: technician routes for the week; jobs placed in machines' idle time where
  possible, travel and overtime minimised (OR-Tools).
- Press *Re-plan this week* to show it is live.

## 4. The customer's view (2 min)

- Open *Customer portal (demo)* → pick the customer of a scheduled job.
- *My machines*: availability, machine status in plain words, savings banner.
- *My savings*: lost production per year without vs with Connected Care next to the fee
  (e.g. Rheinpharm: about CHF 605k saved per year, 22x the fee; even the one-shift
  woodworker recovers the extra cost over a basic contract twice); the faults caught early,
  each with the downtime it avoids.
- *Calendar*: operating hours, blocked periods, planned visits.
- (Prepare by approving one notification draft in *Agent & approvals*, or let the agent
  draft them in step 5.) *Maintenance requests* → **Suggest another date** with a reason.
  The system blocks that day, re-plans and drafts a new slot for the dispatcher. Back in the
  internal portal the new draft is in the inbox.

## 5. The agent (2 min)

- *Agent & approvals* → **Prepare this week's plan** (or show the prepared run).
- Show the briefing (situation, decisions, what needs approval) and expand the tool calls:
  the agent looked at the fleet, re-planned, planned spare parts and drafted customer
  notifications. Everything it writes is a proposal; nothing is sent or ordered without
  approval.
- Type an event: "Lea Hoffmann called in sick for Tuesday" → the agent records the
  absence, re-plans and lists which visits moved. Also try "Brauerei Talblick rejects
  Wednesday, they have a big order until Friday" or ask "Why is machine 12 at the top of the
  list?".
- Without an API key this runs in demo mode: say that the decisions are scripted for the
  demo, while the tools, re-planning and drafts are real.

## 6. Spare parts (1 min)

- *Spare parts*: demand forecast by source (planned jobs, predicted failures, normal wear),
  reorder point and projected stock; **Run parts planning** → small orders are
  auto-approved; **Sync, 14 days later** → SAP purchase requisitions and deliveries.

## 7. The result (2 min, `docs/phase8-evaluation.md`)

Closed loop over 16 weeks, same fleet and same failures for every strategy:

- Breakdowns 21 → 3, availability 99.29 % → 99.91 %.
- AeroComp's service cost −48 % (fewer emergency call-outs, overtime repairs and consequential
  damage), customers' lost production −79 %: the value a Connected Care contract can capture.
- Per machine and year: service cost ≈ 1,300 CHF vs a Connected Care price of 4,000 CHF
  (business case, `AeroComp_Business_Case_v3.xlsx`, sheet 'Connected Care only').
- Honest limits: synthetic data, one seed, false alarms are the main remaining cost.

## If something goes wrong

- No API key / no internet: the agent switches to demo mode automatically; everything else
  runs offline. The map needs internet for its background tiles only.
- Start over: `uv run apm reset-db && uv run apm simulate && uv run apm assess && uv run apm plan`.
