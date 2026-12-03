"""Replay past weeks: predict, plan with both planners, check against ground truth.

For each Monday in the replay period:
1. Assess the fleet with the ML analyzer, using only data before that Monday.
2. Build the week's jobs and plan them with the optimizer and with the naive dispatcher.
3. Score both plans with the same cost model, and check against the simulator's ground
   truth which breakdowns the planned visits would have prevented: a visit prevents a
   failure if it happens on that machine after the degradation started and before the
   failure, for the failure mode that is actually developing.

A purely reactive strategy (no prediction, repair after breakdown) prevents nothing; the
breakdowns counted here are what it would have suffered.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sqlalchemy.orm import Session

from apm.analysis import RunData, predict_fleet
from apm.optimizer.baseline import naive_plan
from apm.optimizer.evaluate import PlanScore, score_plan
from apm.optimizer.model import Plan
from apm.optimizer.problem import Problem, assessments_from_frame, build_problem
from apm.optimizer.solver import solve


@dataclass
class WeekResult:
    monday: pd.Timestamp
    jobs: int
    scores: dict[str, PlanScore]
    prevented: dict[str, int]
    failures_in_week: int  # breakdowns that a reactive strategy would suffer this week


def prevented_failures(problem: Problem, plan: Plan, events: pd.DataFrame) -> int:
    jobs = {j.key: j for j in problem.jobs}
    hit = set()
    for v in plan.visits:
        j = jobs[v.job_key]
        when = plan.at(v.start)
        match = events[
            (events.machine_id == j.machine_id)
            & (events.failure_mode == j.failure_mode)
            & (events.onset <= when)
            & (events.failure > when)
        ]
        hit |= set(match.index)
    return len(hit)


def run_benchmark(
    session: Session,
    data: RunData,
    weeks: int = 8,
    time_limit_s: int = 5,
    threshold: float = 0.5,
) -> list[WeekResult]:
    ref = pd.Timestamp(data.run.reference_date)
    first = ref - pd.Timedelta(days=ref.weekday())  # Monday of the reference week
    mondays = [first - pd.Timedelta(weeks=k) for k in range(weeks, 0, -1)]
    results = []
    for monday in mondays:
        preds = predict_fleet(data, monday, "ml", explain_rows=False)
        problem = build_problem(session, monday.to_pydatetime(), 6, threshold,
                                assessments_from_frame(preds))  # fmt: skip
        plans = {"optimized": solve(problem, time_limit_s), "naive": naive_plan(problem)}
        week_end = monday + pd.Timedelta(days=7)
        results.append(WeekResult(
            monday=monday,
            jobs=len(problem.jobs),
            scores={k: score_plan(problem, p) for k, p in plans.items()},
            prevented={k: prevented_failures(problem, p, data.events) for k, p in plans.items()},
            failures_in_week=int(((data.events.failure >= monday)
                                  & (data.events.failure < week_end)).sum()),
        ))  # fmt: skip
    return results


def benchmark_markdown(results: list[WeekResult]) -> str:
    def total(name: str, attr: str) -> float:
        return sum(getattr(r.scores[name], attr) for r in results)

    def nonnan_mean(values: list[float]) -> float:
        vals = [v for v in values if v == v]
        return sum(vals) / len(vals) if vals else float("nan")

    planners = ["optimized", "naive"]
    lines = [
        "# Phase 3: scheduling benchmark",
        "",
        f"{len(results)} replayed weeks ({results[0].monday:%Y-%m-%d} to "
        f"{results[-1].monday:%Y-%m-%d}), {sum(r.jobs for r in results)} jobs in total. "
        "Each Monday: ML assessment with data known at that time, then both planners plan "
        "the same jobs for Mon-Sat. Costs use the same model for both (see "
        "`optimizer/model.py`).",
        "",
        "| KPI (sum over all weeks) | optimized | naive |",
        "|---|---|---|",
    ]

    def row(label, fn):
        lines.append(f"| {label} | " + " | ".join(fn(p) for p in planners) + " |")

    row("Jobs scheduled", lambda p: f"{sum(r.scores[p].jobs_scheduled for r in results)} / "
                                    f"{sum(r.jobs for r in results)}")  # fmt: skip
    row(
        "Breakdowns prevented by planned visits",
        lambda p: str(sum(r.prevented[p] for r in results)),
    )

    def code_red(p: str) -> str:
        done = sum(r.scores[p].code_red_scheduled for r in results)
        return f"{done} / {sum(r.scores[p].code_red_total for r in results)}"

    row("Code Red jobs scheduled", code_red)
    row(
        "Predictive visits in idle windows (mean share)",
        lambda p: f"{nonnan_mean([r.scores[p].in_idle_window for r in results]):.0%}",
    )
    row("Production stop for maintenance (h)", lambda p: f"{total(p, 'production_stop_h'):,.1f}")
    row("Travel (km)", lambda p: f"{total(p, 'travel_km'):,.0f}")
    row(
        "Service cost: travel + overtime + Saturday (CHF)",
        lambda p: f"{sum(r.scores[p].service_cost for r in results):,.0f}",
    )
    row("Production loss from maintenance (CHF)", lambda p: f"{total(p, 'production_loss'):,.0f}")
    row("Risk cost of waiting (CHF)", lambda p: f"{total(p, 'waiting_risk_cost'):,.0f}")
    row(
        "Risk cost of unscheduled jobs (CHF)", lambda p: f"{total(p, 'unscheduled_risk_cost'):,.0f}"
    )
    row(
        "**Total expected cost (CHF)**",
        lambda p: f"**{sum(r.scores[p].total_cost for r in results):,.0f}**",
    )
    breakdowns = sum(r.failures_in_week for r in results)
    lines += [
        "",
        "*Breakdowns prevented* counts developing failures that a planned visit catches "
        "before they break, including failures that would only have happened after the "
        f"replayed weeks. For scale: {breakdowns} breakdowns fall inside the replayed weeks "
        "in the simulation, which runs without maintenance interventions, i.e. what a purely "
        "reactive strategy (repair after breakdown) would suffer.",
        "",
        "## Per week",
        "",
        "| Week | Jobs | Prevented (opt / naive) | Total cost optimized | Total cost naive |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        o, n = r.scores["optimized"], r.scores["naive"]
        prevented = f"{r.prevented['optimized']} / {r.prevented['naive']}"
        lines.append(
            f"| {r.monday:%Y-%m-%d} | {r.jobs} | {prevented} | "
            f"{o.total_cost:,.0f} | {n.total_cost:,.0f} |"
        )
    lines += [
        "",
        "## Notes",
        "",
        "- Both planners get the same jobs, so the number of prevented breakdowns mostly "
        "reflects the prediction quality; the planners differ in *how* they schedule: idle "
        "windows, travel, overtime and the order of urgent jobs.",
        "- Customer blackout windows and technician absences in the seed data lie in the "
        "future, so they do not constrain the replayed weeks.",
        "- Parts stock is not consumed between weeks.",
        "- Each week is planned independently from a fresh assessment; jobs deferred by the "
        "optimizer reappear in the next week's plan if the risk is still there.",
        "- Not yet modelled: multi-day repairs and overnight stays for far-away sites.",
        "",
    ]
    return "\n".join(lines)
