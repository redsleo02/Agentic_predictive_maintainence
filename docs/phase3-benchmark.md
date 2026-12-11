# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-12 to 2026-11-30), 43 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 43 / 43 | 43 / 43 |
| Breakdowns prevented by planned visits | 35 | 35 |
| Code Red jobs scheduled | 5 / 5 | 5 / 5 |
| Predictive visits in idle windows (mean share) | 2% | 0% |
| Production stop for maintenance (h) | 75.0 | 78.0 |
| Travel (km) | 4,303 | 4,999 |
| Service cost: travel + overtime + Saturday (CHF) | 6,351 | 7,254 |
| Production loss from maintenance (CHF) | 94,010 | 95,510 |
| Risk cost of waiting (CHF) | 82,493 | 89,040 |
| Risk cost of unscheduled jobs (CHF) | 0 | 0 |
| **Total expected cost (CHF)** | **182,855** | **191,804** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 17 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-12 | 5 | 5 / 5 | 23,042 | 23,042 |
| 2026-10-19 | 4 | 4 / 4 | 24,006 | 24,006 |
| 2026-10-26 | 6 | 5 / 5 | 42,228 | 42,500 |
| 2026-11-02 | 7 | 6 / 6 | 15,954 | 16,415 |
| 2026-11-09 | 7 | 6 / 6 | 22,358 | 22,438 |
| 2026-11-16 | 8 | 6 / 6 | 30,513 | 37,888 |
| 2026-11-23 | 5 | 2 / 2 | 21,026 | 21,788 |
| 2026-11-30 | 1 | 1 / 1 | 3,728 | 3,728 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
