# Phase 2: prediction back-test

Train: data before **2026-08-04**. Test: 2026-08-04 to 2026-12-07 (6,250 machine-days). Alarm = P(failure within 30 days) ≥ 50%.

## Summary

| Metric | rules-v1 | ml-hgb-v1 |
|---|---|---|
| Failures detected before they happen | 100 % | 100 % |
| … at least 3 days ahead (time to schedule) | 100 % | 97 % |
| Median warning lead time (days) | 21.27 | 24.22 |
| False-alarm days per machine-month | 0.03 | 0.05 |
| Failure mode correct (on alarms) | 81 % | 80 % |
| RUL error, MAE (days, last 30 days) | 10.03 | 4.96 |
| 7-day: ROC-AUC | 0.98 | 0.98 |
| 7-day: PR-AUC | 0.67 | 0.64 |
| 7-day: precision / recall | 55 % / 69 % | 71 % / 47 % |
| 7-day: Brier score (lower is better) | 0.03 | 0.02 |
| 30-day: ROC-AUC | 0.86 | 0.90 |
| 30-day: PR-AUC | 0.78 | 0.80 |
| 30-day: precision / recall | 98 % / 59 % | 92 % / 62 % |
| 30-day: Brier score (lower is better) | 0.05 | 0.05 |

Base rates: 3.8% of test machine-days are ≤ 7 days before a failure, 13.5% are ≤ 30 days before one.

## Detection per failure mode

**rules-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 7 | 7 | 17.72 |
| COOLER_FOULING | 4 | 4 | 26.56 |
| DRYER_FAILURE | 1 | 1 | 7.17 |
| INLET_VALVE_LEAK | 1 | 1 | 3.07 |
| OIL_DEGRADATION | 8 | 8 | 16.38 |
| OIL_SEPARATOR_CLOG | 9 | 9 | 22.99 |

**ml-hgb-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 7 | 7 | 23.49 |
| COOLER_FOULING | 4 | 4 | 23.08 |
| DRYER_FAILURE | 1 | 1 | 7.17 |
| INLET_VALVE_LEAK | 1 | 1 | 8.07 |
| OIL_DEGRADATION | 8 | 8 | 17.88 |
| OIL_SEPARATOR_CLOG | 9 | 9 | 26.80 |

## How to read this

- **Event level vs day level.** Nearly every failure gets an alarm before it happens, but day-level 30-day recall is lower: early in a degradation the symptoms are still below the noise, so the first days of each 30-day window are missed. The alarm comes later, still with enough lead time to schedule the job.
- **Rules vs ML.** The ML model usually warns earlier and estimates the remaining life better. The rules miss fewer failures in some fleets, so combining both is a possible next step. Their probabilities are fixed curves, not learned.
- **Hard cases.** Lubricant degradation and cooler fouling move the same signals (oil and discharge temperature); cooler fouling depends more on ambient temperature, which is the only thing that separates them.
- **Limitations.** Synthetic data built on the same engineering assumptions as the features, so results are optimistic compared to real fleets. Few test failures per mode, and one simulated fleet per report. The README compares several fleets.

