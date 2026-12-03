# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 8 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 22 | 22 | 7 |
| Breakdowns prevented | 0 | 0 | 15 |
| Planned visits | 0 | 19 | 27 |
| … found and fixed the developing fault | 0 | 0 | 15 |
| … a different fault was developing (wrong diagnosis) | 0 | 0 | 2 |
| … no developing fault (false alarm) | 0 | 19 | 10 |
| Unplanned downtime (operating hours) | 442 h | 442 h | 108 h |
| **Availability** (machine uptime) | **99.53 %** | **99.53 %** | **99.88 %** |
| Planned stops during operation | 0 h | 57 h | 47 h |
| Technician hours | 69 h | 126 h | 80 h |
| Lost production: breakdowns | 810,048 CHF | 810,048 CHF | 108,788 CHF |
| Lost production: planned stops | 0 CHF | 83,625 CHF | 78,905 CHF |
| Emergency call-outs | 17,600 CHF | 17,600 CHF | 5,600 CHF |
| Repair labour (overtime rate) | 5,358 CHF | 5,358 CHF | 2,280 CHF |
| Planned maintenance labour | 0 CHF | 4,332 CHF | 4,180 CHF |
| Travel | 2,464 CHF | 5,611 CHF | 3,646 CHF |
| Overtime (planned) | 0 CHF | 0 CHF | 18 CHF |
| Saturday premiums | 0 CHF | 0 CHF | 750 CHF |
| Spare parts | 4,779 CHF | 16,876 CHF | 5,807 CHF |
| **Service cost** (all except lost production) | **30,201 CHF** | **49,778 CHF** | **22,282 CHF** |
| **Total cost** | **840,249 CHF** | **943,450 CHF** | **209,974 CHF** |
| Saving vs reactive | – | -103,201 CHF (-12 %) | 630,275 CHF (75 %) |
| Saving vs reactive, per year | – | -335,404 CHF | 2,048,393 CHF |

## What this means for the KPIs

- **Machine uptime:** availability 99.53 % (reactive) → 99.88 % (predictive); unplanned downtime 442 h → 108 h of customer operating time; 22 → 7 breakdowns.
- **Service cost (AeroComp):** 30,201 CHF → 22,282 CHF (-26 %). Emergency call-outs and overtime repairs are replaced by planned visits, which need more technician hours (69 h → 80 h).
- **Value for customers:** lost production (breakdowns + planned stops) 810,048 CHF → 187,692 CHF in 16 weeks, about 2,022,654 CHF per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost falls by 26 %, which raises the margin of every service contract. On top, the contract model can capture part of the customer value: uptime guarantees without penalty risk, outcome-based fees or a higher Connected Care price.
- **Per machine and year** (input for the business case): service cost 1,963 CHF → 1,448 CHF, breakdowns 1.43 → 0.46, customers' lost production 52,653 CHF → 12,200 CHF.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 0 breakdowns with 19 visits; the predictive strategy prevented 15 with 27 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 12 of 27 visits did not fix a developing fault (2 of them found a different fault developing). Better diagnosis (e.g. a technician checklist for related failure modes, or a higher alarm threshold for 24/7 plants where every stop is expensive) is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One random seed and one fleet; results vary from run to run.
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- A visit counts only if it addresses the predicted failure mode. On site, a technician would often also fix a different developing fault, so the predictive result is conservative in that respect.
- The ML model is trained once before the evaluation window and not retrained.
