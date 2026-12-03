# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-05 to 2026-11-23), 28 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 28 / 28 | 28 / 28 |
| Breakdowns prevented by planned visits | 19 | 19 |
| Code Red jobs scheduled | 0 / 0 | 0 / 0 |
| Predictive visits in idle windows (mean share) | 6% | 0% |
| Production stop for maintenance (h) | 42.0 | 46.0 |
| Travel (km) | 2,220 | 2,233 |
| Service cost: travel + overtime + Saturday (CHF) | 3,777 | 3,293 |
| Production loss from maintenance (CHF) | 50,585 | 59,785 |
| Risk cost of waiting (CHF) | 47,275 | 42,529 |
| Risk cost of unscheduled jobs (CHF) | 0 | 0 |
| **Total expected cost (CHF)** | **101,636** | **105,607** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 8 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-05 | 4 | 3 / 3 | 15,474 | 15,792 |
| 2026-10-12 | 4 | 3 / 3 | 10,478 | 10,478 |
| 2026-10-19 | 4 | 3 / 3 | 21,454 | 21,628 |
| 2026-10-26 | 5 | 3 / 3 | 13,829 | 17,209 |
| 2026-11-02 | 3 | 3 / 3 | 17,498 | 17,498 |
| 2026-11-09 | 4 | 2 / 2 | 11,346 | 11,346 |
| 2026-11-16 | 2 | 1 / 1 | 2,545 | 2,644 |
| 2026-11-23 | 2 | 1 / 1 | 9,011 | 9,011 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
