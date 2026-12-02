# Phase 8: end-to-end evaluation of maintenance strategies

Closed-loop simulation over **16 weeks** of the simulated fleet (50 compressors, 10 customers, 8 technicians). All strategies face the same machines and the same developing failures; they differ only in the maintenance they do. See `backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.

![Cumulative cost by strategy](img-strategy-comparison.png)

## Results

| | Reactive (repair after breakdown) | Preventive (fixed service intervals) | Predictive (this system) |
|---|---|---|---|
| Breakdowns | 41 | 37 | 7 |
| Breakdowns prevented | 0 | 4 | 34 |
| Planned visits | 0 | 15 | 84 |
| … found and fixed the developing fault | 0 | 2 | 35 |
| … a different fault was developing (wrong diagnosis) | 0 | 0 | 9 |
| … no developing fault (false alarm) | 0 | 13 | 40 |
| Unplanned downtime (operating hours) | 947 h | 850 h | 144 h |
| **Availability** (machine uptime) | **98.99 %** | **99.09 %** | **99.85 %** |
| Planned stops during operation | 0 h | 45 h | 167 h |
| Technician hours | 164 h | 201 h | 209 h |
| Lost production: breakdowns | 2,639,762 € | 2,167,375 € | 361,088 € |
| Lost production: planned stops | 0 € | 144,225 € | 383,765 € |
| Emergency call-outs | 32,800 € | 29,600 € | 5,600 € |
| Repair labour (overtime rate) | 9,576 € | 8,664 € | 2,166 € |
| Planned maintenance labour | 0 € | 3,420 € | 13,940 € |
| Travel | 8,786 € | 12,131 € | 23,572 € |
| Overtime (planned) | 0 € | 0 € | 1,772 € |
| Saturday premiums | 0 € | 0 € | 250 € |
| Spare parts | 8,021 € | 17,044 € | 13,853 € |
| **Service cost** (all except lost production) | **59,183 €** | **70,859 €** | **61,153 €** |
| **Total cost** | **2,698,945 €** | **2,382,459 €** | **806,005 €** |
| Saving vs reactive | – | 316,487 € (12 %) | 1,892,940 € (70 %) |
| Saving vs reactive, per year | – | 1,028,582 € | 6,152,055 € |

## What this means for the KPIs

- **Machine uptime:** availability 98.99 % (reactive) → 99.85 % (predictive); unplanned downtime 947 h → 144 h of customer operating time; 41 → 7 breakdowns.
- **Service cost (AeroComp):** 59,183 € → 61,153 € (+3 %). Emergency call-outs and overtime repairs are replaced by planned visits, which need more technician hours (164 h → 209 h).
- **Value for customers:** lost production (breakdowns + planned stops) 2,639,762 € → 744,852 € in 16 weeks, about 6,158,458 € per year for this fleet.
- **EBIT (AeroComp):** the service organisation's own cost stays about the same; the EBIT effect comes from the contract model: uptime guarantees without penalty risk, outcome-based fees or higher Connected Care prices that capture part of the customer value above, and fewer unplanned overtime jobs.
- **Recurring revenue:** not simulated. The uptime difference is the argument for selling and renewing Connected Care subscriptions.
- **Compared with fixed intervals:** interval service prevented 4 breakdowns with 15 visits; the predictive strategy prevented 34 with 84 visits, because it covers all failure modes and goes where a fault is developing.
- **Where the predictive strategy loses money:** 49 of 84 visits did not fix a developing fault (9 of them found a different fault developing). Better diagnosis (e.g. a technician checklist for related failure modes, or a higher alarm threshold for 24/7 plants where every stop is expensive) is the main lever left.

## Limitations

- Synthetic data: the simulator and the features are built on the same engineering assumptions, so the predictive strategy has an easier task than on a real fleet.
- One random seed and one fleet; results vary from run to run.
- Corrective repairs after a breakdown follow the same rule in all strategies; the scheduler could also speed those up.
- Spare part availability is not a constraint here (stock is assumed sufficient).
- Failure events in the simulator do not depend on the time since the last service, so fixed-interval service only helps when it happens to coincide with a developing fault. On real fleets interval service also delays wear-out; the preventive result is therefore pessimistic.
- A visit counts only if it addresses the predicted failure mode. On site, a technician would often also fix a different developing fault, so the predictive result is conservative in that respect.
- The ML model is trained once before the evaluation window and not retrained.
