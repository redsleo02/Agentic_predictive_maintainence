# Demo script (about 12 minutes)

A walk-through of AeroComp Connected Care for the project presentation: from sensor data to
a planned, confirmed and completed maintenance job, then the business result.

## Before the presentation (once, ~5 minutes)

```bash
cd web && npm install && npm run build && cd ../backend
uv sync
# Demo week: 11 jobs, 2 machines down (one Code Red). reset-db deletes the current data!
uv run apm reset-db --reference-date 2026-12-07 --seed 2
uv run apm simulate --reference-date 2026-12-07 --seed 2 --scenario pitch   # one year of data
uv run apm assess                   # ML health assessment of every machine
uv run apm plan                     # this week's schedule
ant auth login                      # or ANTHROPIC_API_KEY; for the live agents (step 5)
uv run apm agent weekly-plan        # prepares a finished agent run
uv run apm serve                    # http://localhost:8000
```

With the prepared agent run, the briefing, tool calls and drafts are already in *Agent &
approvals* if the network or API is slow during the talk.

`--scenario pitch` adds scripted sensor faults to the random ones (`simulator/scenario.py`), because
a typical week has only a few jobs. The measured results (section 7) do not use the scenario. The
story: machine 12 at Rheinpharm broke down on Sunday (Code Red).

## 1. The problem (1 min, slide)

Compressors break down without warning; downtime costs customers thousands of francs per
hour; AeroComp's service team works reactively with emergency call-outs and overtime.

## 2. From sensors to a diagnosis (2 min)

- *Overview*: fleet status, machines at risk, expected cost of this week's plan vs naive
  dispatching.
- *Fleet & customers* → click machine 42 (Bodensee Glas): the explanation ("pressure drop
  across oil separator 3.6σ above normal, trend +0.4σ/day, estimated failure in ~25 days"),
  the agent's diagnosis and the sensor charts.
- Say: the model learns each machine's normal behaviour (load, temperature, season) and
  flags deviations; back-test over four simulated fleets: 91 % of failures warned at least 3 days
  ahead, about 23 days ahead (README, *Prediction*).

## 3. From diagnosis to a plan (2 min)

- *Jobs*: ranked by expected cost (risk × breakdown cost × contract value), each with its
  reason.
- *Schedule*: technician routes for the week; jobs placed in machines' idle time where
  possible, travel and overtime minimised (OR-Tools).
- Press *Re-plan this week* to show it is live.

## 4. The customer's view (2 min)

- Open *Customer portal (demo)* → pick the customer of a scheduled job.
- *My machines*: availability, machine status in plain words, savings banner.
- *My savings*: lost production per year without vs with Connected Care next to the fee
  (e.g. Rheinpharm: about CHF 252k saved per year, 9.0x the fee); the faults caught early,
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
- Machine 10 is the best example: it stands still and the model gives no cause; the diagnosis
  agent found the clogged oil separator, with evidence from the sensors.
- Type an event: "Lea Hoffmann called in sick for Tuesday" → the agent records the
  absence, re-plans (her visit at Bodensee Glas moves, already confirmed or not) and explains
  what changed.

## 6. Spare parts (1 min)

- *Spare parts*: demand forecast by source (planned jobs, predicted failures, normal wear),
  reorder point and projected stock; **Run parts planning** → small orders are
  auto-approved; **Sync, 14 days later** → SAP purchase requisitions and deliveries.

## 7. The result (2 min, `docs/phase8-evaluation.md`)

Closed loop over 16 weeks, same fleet and same failures for every strategy:

- Demo fleet: breakdowns 30 → 5, availability 99.13 % → 99.88 %.
- AeroComp's service cost −52 % (four fleets: −42 to −52 %; fewer emergency call-outs, overtime
  repairs and consequential damage), customers' lost production −86 % (−72 to −86 %): the value
  a Connected Care contract can capture.
- Per machine and year: service cost ≈ 1,800 CHF (average of four fleets) vs a Connected Care
  price of 4,000 CHF.
- Honest limits: simulated data; about 1 in 7 visits finds no fault.
- Honest finding about the agents: detection comes from the ML model; the agents add the
  explanation, coordination and messages (`docs/agent-evaluation-retest.md`).

## 8. Outlook (30 s)

- Sensor data → TimeNet format (done) → train OpenTSLM → second opinion for the diagnosis agent.
  No model is trained yet (`docs/timenet.md`).

## If something goes wrong

- No API key / no internet: use the prepared agent run (see the tip above); everything else
  runs offline. The map needs internet for its background tiles only.
- Start over: stop `apm serve`, run the block under *Before the presentation* again, then reload.
