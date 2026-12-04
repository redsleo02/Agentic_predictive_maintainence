# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 4 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 21 | 21 | 3 |
| Breakdowns prevented | 0 | 0 | 18 |
| Planned visits | 0 | 17 | 32 |
| … found and fixed the predicted fault | 0 | 0 | 15 |
| … found a different developing fault (inspection checklist) | 0 | 0 | 3 |
| … no developing fault (false alarm) | 0 | 17 | 14 |
| Unplanned downtime (operating hours) | 604 h | 604 h | 74 h |
| **Availability** (machine uptime) | **99.29 %** | **99.29 %** | **99.91 %** |
| Planned stops during operation | 0 h | 51 h | 52 h |
| Technician hours | 86 h | 137 h | 80 h |
| Lost production: breakdowns | 1,163,906 CHF | 1,163,906 CHF | 170,494 CHF |
| Lost production: planned stops | 0 CHF | 77,355 CHF | 71,165 CHF |
| Emergency call-outs | 16,800 CHF | 16,800 CHF | 2,400 CHF |
| Breakdown repair labour (overtime rate) | 7,478 CHF | 7,478 CHF | 1,277 CHF |
| Planned maintenance labour | 0 CHF | 3,876 CHF | 5,146 CHF |
| Travel | 2,260 CHF | 4,878 CHF | 4,486 CHF |
| Overtime (planned) | 0 CHF | 0 CHF | 874 CHF |
| Spare parts | 11,681 CHF | 22,569 CHF | 5,781 CHF |
| **Service cost** (all except lost production) | **38,219 CHF** | **55,601 CHF** | **19,964 CHF** |
| **Total cost** | **1,202,125 CHF** | **1,296,862 CHF** | **261,623 CHF** |
| Saving vs reactive | – | -94,737 CHF (-8 %) | 940,502 CHF (78 %) |
| Saving vs reactive, per year | – | -307,896 CHF | 3,056,633 CHF |

## What this means for the KPIs

- **Machine uptime:** availability 99.29 % (reactive) → 99.91 % (predictive); unplanned downtime 604 h → 74 h of customer operating time; 21 → 3 breakdowns.
- **Service cost (AeroComp):** 38,219 CHF → 19,964 CHF (-48 %). Emergency call-outs, overtime repairs and consequential damage are replaced by planned visits during working hours (technician hours 86 h → 80 h).
- **Value for customers:** lost production (breakdowns + planned stops) 1,163,906 CHF → 241,659 CHF in 16 weeks, about 2,997,304 CHF per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost falls by 48 %, which raises the margin of every service contract. On top, the contract model can capture part of the customer value: uptime guarantees without penalty risk, outcome-based fees or a higher Connected Care price.
- **Per machine and year** (input for the business case): service cost 2,484 CHF → 1,298 CHF, breakdowns 1.36 → 0.20, customers' lost production 75,654 CHF → 15,708 CHF.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 0 breakdowns with 17 visits; the predictive strategy prevented 18 with 32 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 14 of 32 visits found no developing fault (false alarms). A higher alarm threshold for 24/7 plants, where every stop is expensive, is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One random seed and one fleet; results vary from run to run.
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- Breakdown repairs take 1.6x the labour and 3x the parts of the same repair done early (troubleshooting and consequential damage), in line with the rule of thumb that unplanned repairs cost 3-5x planned ones. With equal repair costs the service cost saving would be smaller; the uptime gain would be the same.
- The ML model is trained once before the evaluation window and not retrained.
