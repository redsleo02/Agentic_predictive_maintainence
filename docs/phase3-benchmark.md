# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-05 to 2026-11-23), 27 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 27 / 27 | 27 / 27 |
| Breakdowns prevented by planned visits | 20 | 20 |
| Code Red jobs scheduled | 0 / 0 | 0 / 0 |
| Predictive visits in idle windows (mean share) | 7% | 0% |
| Production stop for maintenance (h) | 45.0 | 47.0 |
| Travel (km) | 2,479 | 2,219 |
| Service cost: travel + overtime + Saturday (CHF) | 3,655 | 3,243 |
| Production loss from maintenance (CHF) | 63,115 | 64,615 |
| Risk cost of waiting (CHF) | 62,108 | 68,828 |
| Risk cost of unscheduled jobs (CHF) | 0 | 0 |
| **Total expected cost (CHF)** | **128,877** | **136,686** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 10 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-05 | 4 | 4 / 4 | 26,416 | 26,416 |
| 2026-10-12 | 4 | 3 / 3 | 10,528 | 10,556 |
| 2026-10-19 | 3 | 3 / 3 | 11,127 | 11,385 |
| 2026-10-26 | 3 | 3 / 3 | 9,401 | 9,401 |
| 2026-11-02 | 3 | 2 / 2 | 29,409 | 35,672 |
| 2026-11-09 | 4 | 3 / 3 | 18,369 | 19,106 |
| 2026-11-16 | 3 | 1 / 1 | 10,128 | 10,651 |
| 2026-11-23 | 3 | 1 / 1 | 13,499 | 13,499 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
