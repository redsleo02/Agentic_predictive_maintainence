# Phase 2: prediction back-test

Train: data before **2026-07-28**. Test: 2026-07-28 to 2026-11-30 (6,250 machine-days). Alarm = P(failure within 30 days) ≥ 50%.

## Summary

| Metric | rules-v1 | ml-hgb-v1 |
|---|---|---|
| Failures detected before they happen | 95 % | 100 % |
| … at least 3 days ahead (time to schedule) | 80 % | 100 % |
| Median warning lead time (days) | 17.39 | 22.18 |
| False-alarm days per machine-month | 0.51 | 0.65 |
| Failure mode correct (on alarms) | 80 % | 81 % |
| RUL error, MAE (days, last 30 days) | 7.03 | 5.40 |
| 7-day: ROC-AUC | 0.97 | 0.98 |
| 7-day: PR-AUC | 0.60 | 0.69 |
| 7-day: precision / recall | 52 % / 66 % | 67 % / 62 % |
| 7-day: Brier score (lower is better) | 0.02 | 0.01 |
| 30-day: ROC-AUC | 0.85 | 0.90 |
| 30-day: PR-AUC | 0.63 | 0.74 |
| 30-day: precision / recall | 72 % / 52 % | 70 % / 65 % |
| 30-day: Brier score (lower is better) | 0.05 | 0.04 |

Base rates: 2.3% of test machine-days are ≤ 7 days before a failure, 8.7% are ≤ 30 days before one.

## Detection per failure mode

**rules-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 8 | 8 | 19.73 |
| COOLER_FOULING | 2 | 2 | 22.53 |
| DRYER_FAILURE | 1 | 1 | 8.61 |
| INLET_VALVE_LEAK | 2 | 2 | 1.77 |
| OIL_DEGRADATION | 3 | 3 | 7.09 |
| OIL_SEPARATOR_CLOG | 4 | 3 | 17.82 |

**ml-hgb-v1**

| Failure mode | Failures | Detected | Median lead (days) |
|---|---|---|---|
| AIR_FILTER_CLOG | 8 | 8 | 26.60 |
| COOLER_FOULING | 2 | 2 | 23.53 |
| DRYER_FAILURE | 1 | 1 | 8.61 |
| INLET_VALVE_LEAK | 2 | 2 | 15.77 |
| OIL_DEGRADATION | 3 | 3 | 11.09 |
| OIL_SEPARATOR_CLOG | 4 | 4 | 22.26 |

## How to read this

- **Event level vs day level.** Nearly every failure gets an alarm before it happens, but day-level 30-day recall is lower: early in a degradation the symptoms are still below the noise, so the first days of each 30-day window are missed. The alarm comes later, still with enough lead time to schedule the job.
- **Rules vs ML.** The rule baseline raises fewer false alarms but warns later and is worse at naming the failure mode and estimating RUL. Its probabilities are fixed curves, not learned. The ML model trades more false-alarm days for earlier warnings.
- **Hard cases.** Lubricant degradation and cooler fouling move the same signals (oil and discharge temperature); cooler fouling depends more on ambient temperature, which is the only thing that separates them.
- **Limitations.** Synthetic data built on the same engineering assumptions as the features, so results are optimistic compared to real fleets. Few test failures per mode, one random seed. Next: repeat over several seeds, compare TimesNet, add OpenTSLM explanations.

