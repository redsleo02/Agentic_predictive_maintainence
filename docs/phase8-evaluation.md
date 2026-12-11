# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 4 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 30 | 28 | 5 |
| Breakdowns prevented | 0 | 2 | 25 |
| Planned visits | 0 | 26 | 33 |
| … found and fixed the predicted fault | 0 | 3 | 20 |
| … found a different developing fault (inspection checklist) | 0 | 0 | 5 |
| … no developing fault (false alarm) | 0 | 23 | 8 |
| Unplanned downtime (operating hours) | 811 h | 761 h | 108 h |
| **Availability** (machine uptime) | **99.13 %** | **99.19 %** | **99.88 %** |
| Planned stops during operation | 0 h | 78 h | 50 h |
| Technician hours | 146 h | 215 h | 93 h |
| Lost production: breakdowns | 1,207,230 CHF | 1,179,668 CHF | 86,181 CHF |
| Lost production: planned stops | 0 CHF | 132,405 CHF | 84,545 CHF |
| Emergency call-outs | 24,000 CHF | 22,400 CHF | 4,000 CHF |
| Breakdown repair labour (overtime rate) | 10,944 CHF | 10,397 CHF | 2,554 CHF |
| Planned maintenance labour | 0 CHF | 5,928 CHF | 4,834 CHF |
| Travel | 5,478 CHF | 8,464 CHF | 6,362 CHF |
| Overtime (planned) | 0 CHF | 0 CHF | 114 CHF |
| Saturday premiums | 0 CHF | 0 CHF | 1,250 CHF |
| Spare parts | 17,468 CHF | 33,921 CHF | 8,725 CHF |
| **Service cost** (all except lost production) | **57,890 CHF** | **81,110 CHF** | **27,838 CHF** |
| **Total cost** | **1,265,120 CHF** | **1,393,182 CHF** | **198,564 CHF** |
| Saving vs reactive | – | -128,062 CHF (-10 %) | 1,066,556 CHF (84 %) |
| Saving vs reactive, per year | – | -416,203 CHF | 3,466,306 CHF |

## What this means for the KPIs

- **Machine uptime:** availability 99.13 % (reactive) → 99.88 % (predictive); unplanned downtime 811 h → 108 h of customer operating time; 30 → 5 breakdowns.
- **Service cost (AeroComp):** 57,890 CHF → 27,838 CHF (-52 %). Emergency call-outs, overtime repairs and consequential damage are replaced by planned visits during working hours (technician hours 146 h → 93 h).
- **Value for customers:** lost production (breakdowns + planned stops) 1,207,230 CHF → 170,726 CHF in 16 weeks, about 3,368,637 CHF per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost falls by 52 %, which raises the margin of every service contract. On top, the contract model can capture part of the customer value: uptime guarantees without penalty risk, outcome-based fees or a higher Connected Care price.
- **Per machine and year** (input for the business case): service cost 3,763 CHF → 1,809 CHF, breakdowns 1.95 → 0.33, customers' lost production 78,470 CHF → 11,097 CHF.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 2 breakdowns with 26 visits; the predictive strategy prevented 25 with 33 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 8 of 33 visits found no developing fault (false alarms). A higher alarm threshold for 24/7 plants, where every stop is expensive, is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One simulated fleet; results vary from fleet to fleet (the README compares four).
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- Breakdown repairs take 1.6x the labour and 3x the parts of the same repair done early (troubleshooting and consequential damage), in line with the rule of thumb that unplanned repairs cost 3-5x planned ones. With equal repair costs the service cost saving would be smaller; the uptime gain would be the same.
- The ML model is trained once before the evaluation window and not retrained.
