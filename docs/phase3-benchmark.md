# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-05 to 2026-11-23), 57 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 55 / 57 | 56 / 57 |
| Breakdowns prevented by planned visits | 36 | 35 |
| Code Red jobs scheduled | 0 / 0 | 0 / 0 |
| Predictive visits in idle windows (mean share) | 8% | 0% |
| Production stop for maintenance (h) | 80.0 | 82.0 |
| Travel (km) | 10,177 | 9,640 |
| Service cost: travel + overtime + Saturday (EUR) | 16,049 | 14,170 |
| Production loss from maintenance (EUR) | 174,645 | 174,490 |
| Risk cost of waiting (EUR) | 251,141 | 446,950 |
| Risk cost of unscheduled jobs (EUR) | 63,600 | 6,922 |
| **Total expected cost (EUR)** | **505,435** | **642,532** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 23 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-05 | 10 | 8 / 8 | 83,681 | 82,338 |
| 2026-10-12 | 6 | 3 / 3 | 64,927 | 67,156 |
| 2026-10-19 | 8 | 3 / 3 | 132,977 | 267,296 |
| 2026-10-26 | 7 | 5 / 5 | 84,883 | 85,209 |
| 2026-11-02 | 9 | 6 / 6 | 32,079 | 32,792 |
| 2026-11-09 | 6 | 4 / 4 | 36,198 | 36,198 |
| 2026-11-16 | 6 | 3 / 3 | 29,768 | 29,768 |
| 2026-11-23 | 5 | 4 / 3 | 40,922 | 41,775 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
