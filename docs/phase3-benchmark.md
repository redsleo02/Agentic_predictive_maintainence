# Phase 3: scheduling benchmark

8 replayed weeks (2026-10-05 to 2026-11-23), 21 jobs in total. Each Monday: ML assessment with data known at that time, then both planners plan the same jobs for Mon-Sat. Costs use the same model for both (see `optimizer/model.py`).

| KPI (sum over all weeks) | optimized | naive |
|---|---|---|
| Jobs scheduled | 21 / 21 | 21 / 21 |
| Breakdowns prevented by planned visits | 19 | 20 |
| Code Red jobs scheduled | 0 / 0 | 0 / 0 |
| Predictive visits in idle windows (mean share) | 9% | 0% |
| Production stop for maintenance (h) | 24.0 | 30.0 |
| Travel (km) | 1,235 | 1,104 |
| Service cost: travel + overtime + Saturday (EUR) | 2,335 | 1,639 |
| Production loss from maintenance (EUR) | 22,140 | 28,140 |
| Risk cost of waiting (EUR) | 35,013 | 31,399 |
| Risk cost of unscheduled jobs (EUR) | 0 | 0 |
| **Total expected cost (EUR)** | **59,488** | **61,178** |

*Breakdowns prevented* counts developing failures that a planned visit catches before they break, including failures that would only have happened after the replayed weeks. For scale: 9 breakdowns fall inside the replayed weeks in the simulation, which runs without maintenance interventions, i.e. what a purely reactive strategy (repair after breakdown) would suffer.

## Per week

| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |
|---|---|---|---|---|
| 2026-10-05 | 3 | 3 / 3 | 20,709 | 20,781 |
| 2026-10-12 | 2 | 2 / 2 | 5,575 | 5,575 |
| 2026-10-19 | 2 | 2 / 2 | 7,316 | 7,316 |
| 2026-10-26 | 3 | 3 / 3 | 7,252 | 7,261 |
| 2026-11-02 | 3 | 3 / 3 | 3,689 | 3,689 |
| 2026-11-09 | 4 | 4 / 4 | 7,328 | 8,501 |
| 2026-11-16 | 3 | 1 / 2 | 6,736 | 7,172 |
| 2026-11-23 | 1 | 1 / 1 | 883 | 883 |

## Notes

- Both planners get the same jobs, so the number of prevented breakdowns mostly reflects the prediction quality; the planners differ in *how* they schedule: idle windows, travel, overtime and the order of urgent jobs.
- Customer blackout windows and technician absences in the seed data lie in the future, so they do not constrain the replayed weeks.
- Parts stock is not consumed between weeks.
- Each week is planned independently from a fresh assessment; jobs deferred by the optimizer reappear in the next week's plan if the risk is still there.
- Not yet modelled: multi-day repairs and overnight stays for far-away sites.
