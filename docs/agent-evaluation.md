# Diagnosis agent: back-test

48 past machine-weeks, agent model `claude-sonnet-5-5`. Cases were chosen before the agent ran: one random week per real fault, every false alarm of the model, and randomly drawn healthy weeks.

| | Model alone | Model + agent |
|---|---|---|
| Alarms on these cases | 27 | 23 |
| Real faults among the alarms | 13 | 13 |
| False alarms | 14 | 10 |
| Alarms that are right | 48% | 57% |
| Right failure mode (real alarms) | 12 | 12 |

- False alarms dismissed: 4 of 14 (29%; 95 % interval 12%-55%)
- Real faults wrongly dismissed: 0 of 13 (0%; 95 % interval 0%-23%)
- Faults the model missed, found by the agent: 0 of 9 (0%; 95 % interval 0%-30%)
- Healthy machines confirmed healthy: 12 of 12 (100%; 95 % interval 76%-100%)
- Answers 'unclear': 10; failed runs: 0
- Tokens: 730,412 in, 47,789 out

## Is the agent better than a stricter threshold?

| | Real alarms kept | False alarms dismissed |
|---|---|---|
| Agent | 13 of 13 | 4 of 14 |
| Model, P30 >= 0.55 | 12 of 13 | 3 of 14 |
| Model, P30 >= 0.60 | 12 of 13 | 4 of 14 |
| Model, P30 >= 0.65 | 12 of 13 | 7 of 14 |
| Model, P30 >= 0.70 | 12 of 13 | 8 of 14 |
| Model, P30 >= 0.75 | 12 of 13 | 10 of 14 |
| Model, P30 >= 0.80 | 12 of 13 | 10 of 14 |

## Does confidence mean anything?

| Confidence | Cases | Right |
|---|---|---|
| low | 16 | 7 |
| medium | 10 | 7 |
| high | 22 | 19 |

## Cases

| Case | Truth | Model | Agent | Confidence |
|---|---|---|---|---|
| m2-2026-08-17 | COOLER_FOULING/OIL_DEGRADATION, fails in 1 d | COOLER_FOULING 53% | COOLER_FOULING | medium |
| m2-2026-08-24 | OIL_DEGRADATION, fails in 6 d | no alarm (37%) | UNCLEAR | low |
| m3-2026-08-17 | AIR_FILTER_CLOG, fails in 1 d | AIR_FILTER_CLOG 97% | AIR_FILTER_CLOG | high |
| m4-2026-09-07 | MOTOR_OVERHEAT, fails in 5 d | no alarm (21%) | UNCLEAR | low |
| m8-2026-09-21 | MOTOR_OVERHEAT, fails in 7 d | no alarm (17%) | NONE | low |
| m8-2026-11-09 | AIR_FILTER_CLOG/OIL_SEPARATOR_CLOG, fails in 9 d | OIL_SEPARATOR_CLOG 97% | OIL_SEPARATOR_CLOG | high |
| m8-2026-11-23 | AIR_FILTER_CLOG, fails in 13 d | AIR_FILTER_CLOG 99% | AIR_FILTER_CLOG | medium |
| m11-2026-09-28 | DRYER_FAILURE, fails in 12 d | no alarm (1%) | NONE | high |
| m13-2026-09-21 | AIR_FILTER_CLOG, fails in 24 d | AIR_FILTER_CLOG 94% | AIR_FILTER_CLOG | high |
| m14-2026-10-12 | AIR_FILTER_CLOG, fails in 16 d | no alarm (2%) | UNCLEAR | low |
| m15-2026-11-02 | INLET_VALVE_LEAK, fails in 9 d | no alarm (6%) | NONE | high |
| m16-2026-11-30 | COOLER_FOULING, fails in 28 d | no alarm (6%) | NONE | high |
| m17-2026-08-31 | COOLER_FOULING, fails in 7 d | COOLER_FOULING 90% | COOLER_FOULING | medium |
| m18-2026-10-26 | AIR_FILTER_CLOG, fails in 11 d | AIR_FILTER_CLOG 99% | AIR_FILTER_CLOG | high |
| m22-2026-10-19 | AIR_FILTER_CLOG, fails in 6 d | AIR_FILTER_CLOG 99% | AIR_FILTER_CLOG | high |
| m25-2026-11-09 | OIL_SEPARATOR_CLOG, fails in 12 d | OIL_SEPARATOR_CLOG 90% | OIL_SEPARATOR_CLOG | high |
| m28-2026-09-07 | COOLER_FOULING/OIL_SEPARATOR_CLOG, fails in 7 d | OIL_SEPARATOR_CLOG 98% | OIL_SEPARATOR_CLOG | high |
| m29-2026-08-31 | INLET_VALVE_LEAK/OIL_SEPARATOR_CLOG, fails in 5 d | no alarm (16%) | NONE | medium |
| m29-2026-09-14 | OIL_SEPARATOR_CLOG, fails in 0 d | no alarm (14%) | UNCLEAR | low |
| m38-2026-08-17 | AIR_FILTER_CLOG, fails in 3 d | AIR_FILTER_CLOG 99% | AIR_FILTER_CLOG | high |
| m43-2026-09-07 | AIR_FILTER_CLOG, fails in 9 d | AIR_FILTER_CLOG 99% | AIR_FILTER_CLOG | high |
| m46-2026-09-07 | OIL_DEGRADATION, fails in 10 d | COOLER_FOULING 91% | UNCLEAR | low |
| m49-2026-08-10 | healthy | COOLER_FOULING 66% | UNCLEAR | low |
| m16-2026-08-31 | healthy | INLET_VALVE_LEAK 58% | NONE | medium |
| m19-2026-08-31 | healthy | AIR_FILTER_CLOG 64% | NONE | medium |
| m46-2026-09-21 | healthy | COOLER_FOULING 85% | UNCLEAR | low |
| m17-2026-09-28 | healthy | AIR_FILTER_CLOG 62% | NONE | low |
| m38-2026-11-02 | healthy | AIR_FILTER_CLOG 87% | UNCLEAR | low |
| m2-2026-11-16 | healthy | COOLER_FOULING 74% | COOLER_FOULING | low |
| m40-2026-11-16 | healthy | COOLER_FOULING 53% | UNCLEAR | low |
| m2-2026-11-23 | healthy | COOLER_FOULING 52% | COOLER_FOULING | medium |
| m2-2026-11-30 | healthy | COOLER_FOULING 82% | COOLER_FOULING | medium |
| m3-2026-11-30 | healthy | AIR_FILTER_CLOG 74% | AIR_FILTER_CLOG | low |
| m2-2026-12-07 | healthy | COOLER_FOULING 82% | COOLER_FOULING | low |
| m18-2026-12-07 | healthy | AIR_FILTER_CLOG 51% | NONE | low |
| m22-2026-12-07 | healthy | AIR_FILTER_CLOG 62% | UNCLEAR | low |
| m5-2026-08-10 | healthy | no alarm (5%) | NONE | high |
| m32-2026-08-10 | healthy | no alarm (3%) | NONE | high |
| m9-2026-09-14 | healthy | no alarm (3%) | NONE | medium |
| m16-2026-09-28 | healthy | no alarm (9%) | NONE | medium |
| m7-2026-10-19 | healthy | no alarm (3%) | NONE | high |
| m7-2026-11-02 | healthy | no alarm (3%) | NONE | high |
| m16-2026-11-09 | healthy | no alarm (4%) | NONE | high |
| m44-2026-11-09 | healthy | no alarm (5%) | NONE | high |
| m33-2026-11-16 | healthy | no alarm (3%) | NONE | high |
| m23-2026-11-23 | healthy | no alarm (3%) | NONE | high |
| m34-2026-11-30 | healthy | no alarm (3%) | NONE | high |
| m47-2026-12-07 | healthy | no alarm (1%) | NONE | high |

## Limits

- Simulated data from one random seed. The agent's prompt describes the same fault signatures the simulator uses, so real machines will be harder.
- Few cases, so the intervals are wide. The group sizes are not the real mix of weeks.
- Faults that start later or fail more than 30 days ahead are left out.
