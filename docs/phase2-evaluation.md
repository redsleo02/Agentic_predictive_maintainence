# Phase 2: prediction back-test

Train: data before **2026-07-28**. Test: 2026-07-28 to 2026-11-30 (6,250 machine-days). Alarm = P(failure within 30 days) ≥ 50%.

## Summary

| Metric | rules-v1 | ml-hgb-v1 |
|---|---|---|
| Failures detected before they happen | 100 % | 95 % |
| … at least 3 days ahead (time to schedule) | 90 % | 95 % |
| Median warning lead time (days) | 14.78 | 21.37 |
| False-alarm days per machine-month | 0.30 | 0.60 |
| Failure mode correct (on alarms) | 79 % | 89 % |
| RUL error, MAE (days, last 30 days) | 5.65 | 4.64 |
| 7-day: ROC-AUC | 0.96 | 0.95 |
| 7-day: PR-AUC | 0.68 | 0.63 |
| 7-day: precision / recall | 61 % / 71 % | 65 % / 56 % |
| 7-day: Brier score (lower is better) | 0.01 | 0.01 |
| 30-day: ROC-AUC | 0.83 | 0.82 |
| 30-day: PR-AUC | 0.63 | 0.66 |
| 30-day: precision / recall | 81 % / 50 % | 70 % / 57 % |
| 30-day: Brier score (lower is better) | 0.05 | 0.05 |

Base rates: 2.5% of test machine-days are ≤ 7 days before a failure, 8.7% are ≤ 30 days before one.

## Detection per failure mode

**rules-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 8 | 8 | 17.63 |
| COOLER_FOULING | 2 | 2 | 22.53 |
| DRYER_FAILURE | 1 | 1 | 8.61 |
| INLET_VALVE_LEAK | 2 | 2 | 2.34 |
| MOTOR_OVERHEAT | 2 | 2 | 8.53 |
| OIL_DEGRADATION | 2 | 2 | 17.16 |
| OIL_SEPARATOR_CLOG | 4 | 4 | 17.60 |

**ml-hgb-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 8 | 8 | 21.63 |
| COOLER_FOULING | 2 | 2 | 24.53 |
| DRYER_FAILURE | 1 | 1 | 8.61 |
| INLET_VALVE_LEAK | 2 | 2 | 8.34 |
| MOTOR_OVERHEAT | 2 | 1 | 22.69 |
| OIL_DEGRADATION | 2 | 2 | 17.16 |
| OIL_SEPARATOR_CLOG | 4 | 4 | 22.60 |

## How to read this

- **Event level vs day level.** Nearly every failure gets an alarm before it happens, but day-level 30-day recall is lower: early in a degradation the symptoms are still below the noise, so the first days of each 30-day window are missed. The alarm comes later, still with enough lead time to schedule the job.
- **Rules vs ML.** The rule baseline raises fewer false alarms but warns later and is worse at naming the failure mode and estimating RUL. Its probabilities are fixed curves, not learned. The ML model trades more false-alarm days for earlier warnings.
- **Hard cases.** Lubricant degradation and cooler fouling move the same signals (oil and discharge temperature); cooler fouling depends more on ambient temperature, which is the only thing that separates them.
- **Limitations.** Synthetic data built on the same engineering assumptions as the features, so results are optimistic compared to real fleets. Few test failures per mode, one random seed. Next: repeat over several seeds, compare TimesNet, add OpenTSLM explanations.

