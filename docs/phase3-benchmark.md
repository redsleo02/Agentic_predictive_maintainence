# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-05 to 2026-11-23), 28 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 28 / 28 | 28 / 28 |
| Breakdowns prevented by planned visits | 19 | 19 |
| Code Red jobs scheduled | 0 / 0 | 0 / 0 |
| Predictive visits in idle windows (mean share) | 12% | 0% |
| Production stop for maintenance (h) | 37.0 | 44.0 |
| Travel (km) | 1,982 | 2,238 |
| Service cost: travel + overtime + Saturday (CHF) | 3,685 | 3,302 |
| Production loss from maintenance (CHF) | 48,510 | 59,510 |
| Risk cost of waiting (CHF) | 50,641 | 47,370 |
| Risk cost of unscheduled jobs (CHF) | 0 | 0 |
| **Total expected cost (CHF)** | **102,836** | **110,182** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 8 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-05 | 4 | 3 / 3 | 15,971 | 16,103 |
| 2026-10-12 | 3 | 3 / 3 | 9,598 | 9,598 |
| 2026-10-19 | 5 | 3 / 3 | 22,776 | 22,978 |
| 2026-10-26 | 4 | 3 / 3 | 12,583 | 15,498 |
| 2026-11-02 | 3 | 3 / 3 | 18,781 | 21,666 |
| 2026-11-09 | 3 | 2 / 2 | 9,805 | 9,805 |
| 2026-11-16 | 3 | 1 / 1 | 3,665 | 4,876 |
| 2026-11-23 | 3 | 1 / 1 | 9,658 | 9,658 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
