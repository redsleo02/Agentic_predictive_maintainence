# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 8 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 23 | 20 | 5 |
| Breakdowns prevented | 0 | 3 | 18 |
| Planned visits | 0 | 15 | 29 |
| … found and fixed the developing fault | 0 | 3 | 18 |
| … a different fault was developing (wrong diagnosis) | 0 | 0 | 2 |
| … no developing fault (false alarm) | 0 | 12 | 9 |
| Unplanned downtime (operating hours) | 507 h | 448 h | 82 h |
| **Availability** (machine uptime) | **99.46 %** | **99.52 %** | **99.91 %** |
| Planned stops during operation | 0 h | 45 h | 44 h |
| Technician hours | 67 h | 104 h | 75 h |
| Lost production: breakdowns | 491,239 € | 410,414 € | 58,185 € |
| Lost production: planned stops | 0 € | 65,025 € | 45,615 € |
| Emergency call-outs | 18,400 € | 16,000 € | 4,000 € |
| Repair labour (overtime rate) | 5,016 € | 4,560 € | 1,710 € |
| Planned maintenance labour | 0 € | 3,420 € | 4,102 € |
| Travel | 2,500 € | 4,622 € | 2,928 € |
| Overtime (planned) | 0 € | 0 € | 164 € |
| Saturday premiums | 0 € | 0 € | 500 € |
| Spare parts | 3,590 € | 13,285 € | 4,767 € |
| **Service cost** (all except lost production) | **29,506 €** | **41,887 €** | **18,170 €** |
| **Total cost** | **520,744 €** | **517,326 €** | **121,970 €** |
| Saving vs reactive | – | 3,418 € (1 %) | 398,774 € (77 %) |
| Saving vs reactive, per year | – | 11,109 € | 1,296,017 € |

## What this means for the KPIs

- **Machine uptime:** availability 99.46 % (reactive) → 99.91 % (predictive); unplanned downtime 507 h → 82 h of customer operating time; 23 → 5 breakdowns.
- **Service cost (AeroComp):** 29,506 € → 18,170 € (-38 %). Emergency call-outs and overtime repairs are replaced by planned visits, which need more technician hours (67 h → 75 h).
- **Value for customers:** lost production (breakdowns + planned stops) 491,239 € → 103,800 € in 16 weeks, about 1,259,176 € per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost falls by 38 %, which raises the margin of every service contract. On top, the contract model can capture part of the customer value: uptime guarantees without penalty risk, outcome-based fees or a higher Connected Care price.
- **Per machine and year** (input for the business case): service cost 1,918 € → 1,181 €, breakdowns 1.50 → 0.33, customers' lost production 31,931 € → 6,747 €.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 3 breakdowns with 15 visits; the predictive strategy prevented 18 with 29 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 11 of 29 visits did not fix a developing fault (2 of them found a different fault developing). Better diagnosis (e.g. a technician checklist for related failure modes, or a higher alarm threshold for 24/7 plants where every stop is expensive) is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One random seed and one fleet; results vary from run to run.
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- A visit counts only if it addresses the predicted failure mode. On site, a technician would often also fix a different developing fault, so the predictive result is conservative in that respect.
- The ML model is trained once before the evaluation window and not retrained.
