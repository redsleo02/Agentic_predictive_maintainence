# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 4 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 22 | 21 | 5 |
| Breakdowns prevented | 0 | 1 | 17 |
| Planned visits | 0 | 19 | 29 |
| … found and fixed the predicted fault | 0 | 1 | 15 |
| … found a different developing fault (inspection checklist) | 0 | 0 | 2 |
| … no developing fault (false alarm) | 0 | 18 | 12 |
| Unplanned downtime (operating hours) | 442 h | 422 h | 57 h |
| **Availability** (machine uptime) | **99.53 %** | **99.55 %** | **99.94 %** |
| Planned stops during operation | 0 h | 57 h | 58 h |
| Technician hours | 98 h | 148 h | 88 h |
| Lost production: breakdowns | 810,048 CHF | 799,810 CHF | 34,050 CHF |
| Lost production: planned stops | 0 CHF | 82,425 CHF | 91,725 CHF |
| Emergency call-outs | 17,600 CHF | 16,800 CHF | 4,000 CHF |
| Breakdown repair labour (overtime rate) | 8,573 CHF | 8,208 CHF | 2,736 CHF |
| Planned maintenance labour | 0 CHF | 4,332 CHF | 4,786 CHF |
| Travel | 2,464 CHF | 5,262 CHF | 3,776 CHF |
| Saturday premiums | 0 CHF | 0 CHF | 500 CHF |
| Spare parts | 14,337 CHF | 25,352 CHF | 9,537 CHF |
| **Service cost** (all except lost production) | **42,974 CHF** | **59,954 CHF** | **25,335 CHF** |
| **Total cost** | **853,022 CHF** | **942,189 CHF** | **151,110 CHF** |
| Saving vs reactive | – | -89,167 CHF (-10 %) | 701,912 CHF (82 %) |
| Saving vs reactive, per year | – | -289,794 CHF | 2,281,213 CHF |

## What this means for the KPIs

- **Machine uptime:** availability 99.53 % (reactive) → 99.94 % (predictive); unplanned downtime 442 h → 57 h of customer operating time; 22 → 5 breakdowns.
- **Service cost (AeroComp):** 42,974 CHF → 25,335 CHF (-41 %). Emergency call-outs and overtime repairs are replaced by planned visits, which need more technician hours (98 h → 88 h).
- **Value for customers:** lost production (breakdowns + planned stops) 810,048 CHF → 125,775 CHF in 16 weeks, about 2,223,886 CHF per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost falls by 41 %, which raises the margin of every service contract. On top, the contract model can capture part of the customer value: uptime guarantees without penalty risk, outcome-based fees or a higher Connected Care price.
- **Per machine and year** (input for the business case): service cost 2,793 CHF → 1,647 CHF, breakdowns 1.43 → 0.33, customers' lost production 52,653 CHF → 8,175 CHF.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 1 breakdowns with 19 visits; the predictive strategy prevented 17 with 29 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 12 of 29 visits found no developing fault (false alarms). A higher alarm threshold for 24/7 plants, where every stop is expensive, is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One random seed and one fleet; results vary from run to run.
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- Breakdown repairs take 1.6x the labour and 3x the parts of the same repair done early (troubleshooting and consequential damage), in line with the rule of thumb that unplanned repairs cost 3-5x planned ones. With equal repair costs the service cost saving would be smaller; the uptime gain would be the same.
- The ML model is trained once before the evaluation window and not retrained.
