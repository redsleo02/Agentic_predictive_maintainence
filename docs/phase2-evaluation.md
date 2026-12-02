# Phase 2: prediction back-test

Train: data before **2026-07-28**. Test: 2026-07-28 to 2026-11-30 (6,250 machine-days). Alarm = P(failure within 30 days) ≥ 50%.

## Summary

| Metric | rules-v1 | ml-hgb-v1 |
|---|---|---|
| Failures detected before they happen | 93 % | 98 % |
| … at least 3 days ahead (time to schedule) | 90 % | 98 % |
| Median warning lead time (days) | 19.75 | 26.69 |
| False-alarm days per machine-month | 0.49 | 1.63 |
| Failure mode correct (on alarms) | 61 % | 80 % |
| RUL error, MAE (days, last 30 days) | 12.82 | 5.57 |
| 7-day: ROC-AUC | 0.93 | 0.92 |
| 7-day: PR-AUC | 0.59 | 0.63 |
| 7-day: precision / recall | 57 % / 56 % | 60 % / 63 % |
| 7-day: Brier score (lower is better) | 0.03 | 0.03 |
| 30-day: ROC-AUC | 0.81 | 0.84 |
| 30-day: PR-AUC | 0.68 | 0.74 |
| 30-day: precision / recall | 81 % / 48 % | 66 % / 65 % |
| 30-day: Brier score (lower is better) | 0.10 | 0.10 |

Base rates: 5.1% of test machine-days are ≤ 7 days before a failure, 19.2% are ≤ 30 days before one.

## Detection per failure mode

**rules-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 15 | 15 | 22.48 |
| COOLER_FOULING | 8 | 7 | 29.04 |
| DRYER_FAILURE | 1 | 1 | 9.12 |
| INLET_VALVE_LEAK | 3 | 3 | 14.71 |
| MOTOR_OVERHEAT | 2 | 2 | 6.30 |
| OIL_DEGRADATION | 9 | 8 | 14.98 |
| OIL_SEPARATOR_CLOG | 3 | 2 | 17.76 |

**ml-hgb-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 15 | 15 | 29.43 |
| COOLER_FOULING | 8 | 8 | 29.21 |
| DRYER_FAILURE | 1 | 1 | 27.12 |
| INLET_VALVE_LEAK | 3 | 3 | 26.25 |
| MOTOR_OVERHEAT | 2 | 2 | 7.30 |
| OIL_DEGRADATION | 9 | 8 | 21.09 |
| OIL_SEPARATOR_CLOG | 3 | 3 | 28.52 |

## How to read this

- **Event level vs day level.** Nearly every failure gets an alarm before it happens, but day-level 30-day recall is lower: early in a degradation the symptoms are still below the noise, so the first days of each 30-day window are missed. The alarm comes later, still with enough lead time to schedule the job.
- **Rules vs ML.** The rule baseline raises fewer false alarms but warns later and is worse at naming the failure mode and estimating RUL. Its probabilities are fixed curves, not learned. The ML model trades more false-alarm days for earlier warnings.
- **Hard cases.** Lubricant degradation and cooler fouling move the same signals (oil and discharge temperature); cooler fouling depends more on ambient temperature, which is the only thing that separates them.
- **Limitations.** Synthetic data built on the same engineering assumptions as the features, so results are optimistic compared to real fleets. Few test failures per mode, one random seed. Next: repeat over several seeds, compare TimesNet, add OpenTSLM explanations.

