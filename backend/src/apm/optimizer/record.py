"""Plan + store + record KPIs in one step (used by CLI, agent tool and API)."""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from apm.db.models import PlanRun
from apm.optimizer.baseline import naive_plan
from apm.optimizer.evaluate import PlanScore, score_plan
from apm.optimizer.model import Plan
from apm.optimizer.problem import Problem, build_problem
from apm.optimizer.solver import solve
from apm.optimizer.store import release_absent, store_plan


def _kpis(score: PlanScore) -> dict:
    d = {k: (None if isinstance(v, float) and v != v else v) for k, v in asdict(score).items()}
    d["service_cost"] = score.service_cost
    d["total_cost"] = score.total_cost
    return d


def plan_week(
    session: Session,
    plan_start: datetime,
    horizon_days: int = 6,
    time_limit_s: int = 10,
    threshold: float = 0.5,
) -> tuple[Problem, Plan, PlanScore, PlanScore]:
    """Build the week's problem, solve it, store the jobs and record the KPIs."""
    release_absent(session, plan_start, horizon_days)
    problem = build_problem(session, plan_start, horizon_days, threshold)
    plan = (
        solve(problem, time_limit_s)
        if problem.jobs
        else Plan("optimized", plan_start, horizon_days, [], [])
    )
    naive = naive_plan(problem)
    store_plan(session, problem, plan)
    opt_score, naive_score = score_plan(problem, plan), score_plan(problem, naive)
    session.add(
        PlanRun(
            created_at=datetime.now(UTC).replace(tzinfo=None),
            plan_start=plan_start,
            jobs=len(problem.jobs),
            kpis={"optimized": _kpis(opt_score), "naive": _kpis(naive_score)},
        )
    )
    session.flush()
    return problem, plan, opt_score, naive_score
