# Diagnosis agent: back-test

40 past machine-weeks, agent model `claude-sonnet-5-5`. Cases were chosen before the agent ran: one random week per real fault, every false alarm of the model, and randomly drawn healthy weeks.

| | Model alone | Model + agent |
|---|---|---|
| Alarms on these cases | 17 | 16 |
| Real faults among the alarms | 17 | 16 |
| False alarms | 0 | 0 |
| Alarms that are right | 100% | 100% |
| Right failure mode (real alarms) | 16 | 16 |

- False alarms dismissed: n/a
- Real faults wrongly dismissed: 1 of 17 (6%; 95 % interval 1%-27%)
- Faults the model missed, found by the agent: 2 of 11 (18%; 95 % interval 5%-48%)
- Healthy machines confirmed healthy: 12 of 12 (100%; 95 % interval 76%-100%)
- Answers 'unclear': 2; failed runs: 0
- Tokens: 601,055 in, 35,037 out

## Is the agent better than a stricter threshold?

| | Real alarms kept | False alarms dismissed |
|---|---|---|
| Agent | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.55 | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.60 | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.65 | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.70 | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.75 | 16 of 17 | 0 of 0 |
| Model, P30 >= 0.80 | 16 of 17 | 0 of 0 |

## Does confidence mean anything?

| Confidence | Cases | Right |
|---|---|---|
| low | 2 | 2 |
| medium | 10 | 6 |
| high | 28 | 24 |

## Cases

| Case | Truth | Model | Agent | Confidence |
|---|---|---|---|---|
| m2-2026-09-21 | AIR_FILTER_CLOG, fails in 2 d | AIR_FILTER_CLOG 96% | AIR_FILTER_CLOG | high |
| m5-2026-10-12 | COOLER_FOULING, fails in 12 d | COOLER_FOULING 93% | COOLER_FOULING | medium |
| m9-2026-09-28 | OIL_SEPARATOR_CLOG, fails in 12 d | OIL_SEPARATOR_CLOG 95% | OIL_SEPARATOR_CLOG | high |
| m11-2026-08-17 | MOTOR_OVERHEAT, fails in 7 d | no alarm (2%) | NONE | high |
| m12-2026-11-16 | AIR_FILTER_CLOG, fails in 23 d | AIR_FILTER_CLOG 97% | AIR_FILTER_CLOG | medium |
| m14-2026-10-12 | AIR_FILTER_CLOG, fails in 15 d | AIR_FILTER_CLOG 51% | NONE | medium |
| m15-2026-10-12 | OIL_DEGRADATION, fails in 25 d | no alarm (38%) | NONE | medium |
| m19-2026-10-26 | COOLER_FOULING, fails in 28 d | no alarm (6%) | NONE | high |
| m20-2026-10-05 | AIR_FILTER_CLOG, fails in 15 d | no alarm (3%) | NONE | high |
| m20-2026-11-23 | OIL_DEGRADATION, fails in 16 d | no alarm (12%) | NONE | high |
| m23-2026-12-07 | COOLER_FOULING, fails in 18 d | no alarm (16%) | NONE | medium |
| m24-2026-08-10 | AIR_FILTER_CLOG, fails in 6 d | AIR_FILTER_CLOG 85% | AIR_FILTER_CLOG | high |
| m27-2026-10-05 | OIL_SEPARATOR_CLOG, fails in 8 d | OIL_SEPARATOR_CLOG 95% | OIL_SEPARATOR_CLOG | high |
| m28-2026-10-26 | MOTOR_OVERHEAT/OIL_SEPARATOR_CLOG, fails in 0 d | OIL_SEPARATOR_CLOG 97% | OIL_SEPARATOR_CLOG | high |
| m28-2026-11-09 | MOTOR_OVERHEAT, fails in 8 d | no alarm (4%) | MOTOR_OVERHEAT | medium |
| m29-2026-11-16 | AIR_FILTER_CLOG, fails in 10 d | AIR_FILTER_CLOG 97% | AIR_FILTER_CLOG | high |
| m30-2026-12-07 | OIL_SEPARATOR_CLOG, fails in 13 d | OIL_SEPARATOR_CLOG 97% | OIL_SEPARATOR_CLOG | high |
| m31-2026-08-31 | AIR_FILTER_CLOG, fails in 10 d | AIR_FILTER_CLOG 92% | AIR_FILTER_CLOG | high |
| m32-2026-08-10 | INLET_VALVE_LEAK, fails in 6 d | no alarm (35%) | UNCLEAR | low |
| m33-2026-08-17 | AIR_FILTER_CLOG/OIL_DEGRADATION, fails in 2 d | AIR_FILTER_CLOG 95% | AIR_FILTER_CLOG | high |
| m34-2026-08-24 | OIL_SEPARATOR_CLOG, fails in 14 d | no alarm (48%) | OIL_SEPARATOR_CLOG | high |
| m35-2026-10-26 | OIL_DEGRADATION, fails in 13 d | no alarm (17%) | NONE | medium |
| m40-2026-10-05 | DRYER_FAILURE/OIL_DEGRADATION, fails in 1 d | DRYER_FAILURE 89% | DRYER_FAILURE | high |
| m40-2026-10-26 | OIL_DEGRADATION, fails in 1 d | DRYER_FAILURE 82% | OIL_DEGRADATION | medium |
| m40-2026-11-02 | AIR_FILTER_CLOG, fails in 15 d | no alarm (1%) | UNCLEAR | low |
| m43-2026-09-28 | AIR_FILTER_CLOG/OIL_SEPARATOR_CLOG, fails in 1 d | OIL_SEPARATOR_CLOG 99% | OIL_SEPARATOR_CLOG | high |
| m43-2026-10-05 | AIR_FILTER_CLOG, fails in 2 d | AIR_FILTER_CLOG 98% | AIR_FILTER_CLOG | high |
| m47-2026-08-31 | AIR_FILTER_CLOG, fails in 10 d | AIR_FILTER_CLOG 86% | AIR_FILTER_CLOG | high |
| m3-2026-08-10 | healthy | no alarm (3%) | NONE | high |
| m18-2026-08-10 | healthy | no alarm (5%) | NONE | high |
| m29-2026-08-10 | healthy | no alarm (1%) | NONE | high |
| m28-2026-08-17 | healthy | no alarm (6%) | NONE | high |
| m10-2026-08-31 | healthy | no alarm (3%) | NONE | medium |
| m7-2026-09-28 | healthy | no alarm (4%) | NONE | high |
| m4-2026-10-19 | healthy | no alarm (10%) | NONE | high |
| m10-2026-11-09 | healthy | no alarm (5%) | NONE | medium |
| m44-2026-11-09 | healthy | no alarm (6%) | NONE | high |
| m16-2026-11-23 | healthy | no alarm (7%) | NONE | high |
| m22-2026-11-23 | healthy | no alarm (7%) | NONE | high |
| m36-2026-11-23 | healthy | no alarm (2%) | NONE | high |

## Limits

- Simulated data from one random seed. The agent's prompt describes the same fault signatures the simulator uses, so real machines will be harder.
- Few cases, so the intervals are wide. The group sizes are not the real mix of weeks.
- Faults that start later or fail more than 30 days ahead are left out.
