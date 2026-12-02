"""Spare part demand forecast, weekly buckets.

Three sources, each kept separate so planners can see where demand comes from:

- **committed**: parts of open and confirmed maintenance jobs, in the week of the job
  (unscheduled jobs: this week).
- **predicted**: machines with a failure risk but no job yet. Expected quantity =
  P(failure within 30 days) x parts of the likely failure mode, in the week of the predicted
  failure (remaining useful life, capped at 4 weeks).
- **baseline**: normal wear for weeks 5+ (beyond the prediction horizon). Failure rates per
  failure mode are estimated from the service history (failures per running hour, whole
  fleet) and applied to each machine's planned running hours.

Demand is treated as Poisson, so the variance of a sum equals its mean.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.catalog import applicable_failure_modes, required_parts
from apm.db.models import (
    FailureMode,
    JobPart,
    JobStatus,
    Machine,
    MachineModel,
    MaintenanceJob,
    Part,
    SimulatedFailure,
    SimulationRun,
)
from apm.optimizer.problem import latest_assessments
from apm.seed import weekly_operating_hours

WEEKS = 8
PREDICTION_WEEKS = 4
OPEN_JOBS = [JobStatus.PROPOSED, JobStatus.SCHEDULED, JobStatus.CONFIRMED, JobStatus.IN_PROGRESS]


@dataclass
class PartForecast:
    part_id: int
    sku: str
    name: str
    committed: list[float] = field(default_factory=lambda: [0.0] * WEEKS)
    predicted: list[float] = field(default_factory=lambda: [0.0] * WEEKS)
    baseline: list[float] = field(default_factory=lambda: [0.0] * WEEKS)
    jobs: list[int] = field(default_factory=list)  # job ids with committed demand

    @property
    def total(self) -> list[float]:
        return [c + p + b for c, p, b in zip(self.committed, self.predicted, self.baseline,
                                             strict=True)]  # fmt: skip


def _week(now: datetime, when: datetime | None) -> int:
    if when is None:
        return 0
    return min(max(int((when - now).days // 7), 0), WEEKS - 1)


def failure_rates(session: Session, now: datetime) -> dict[str, float]:
    """Failures per running hour by failure mode, from the service history before ``now``.

    The service history here is the simulator's record of past breakdowns; in production it
    would come from corrective job records.
    """
    run = session.scalars(select(SimulationRun).order_by(SimulationRun.id.desc())).first()
    if run is None:
        return {}
    history_days = max((min(now, run.reference_date) - run.start).days, 1)
    counts: dict[str, int] = defaultdict(int)
    for f in session.scalars(select(SimulatedFailure).where(
            SimulatedFailure.run_id == run.id, SimulatedFailure.failure < now)):  # fmt: skip
        counts[f.failure_mode.code] += 1
    # Exposure: planned running hours of the machines a mode can affect.
    exposure: dict[str, float] = defaultdict(float)
    modes_by_model: dict[int, list[str]] = {}
    for m in session.scalars(select(Machine)):
        if m.model_id not in modes_by_model:
            modes_by_model[m.model_id] = [
                fm.code for fm in applicable_failure_modes(session, m.model)
            ]
        hours = weekly_operating_hours(m.usage_schedule.weekly_hours) * history_days / 7
        for code in modes_by_model[m.model_id]:
            exposure[code] += hours
    return {code: counts.get(code, 0) / exposure[code] for code in exposure if exposure[code]}


def forecast_demand(session: Session, now: datetime) -> dict[int, PartForecast]:
    parts = {p.id: p for p in session.scalars(select(Part))}
    out = {pid: PartForecast(pid, p.sku, p.name) for pid, p in parts.items()}

    # 1. committed: parts of open jobs
    busy_machines: set[int] = set()
    for j in session.scalars(select(MaintenanceJob).where(MaintenanceJob.status.in_(OPEN_JOBS))):
        busy_machines.add(j.machine_id)
        w = _week(now, j.scheduled_start)
        for jp in session.scalars(select(JobPart).where(JobPart.job_id == j.id)):
            out[jp.part_id].committed[w] += jp.quantity
            out[jp.part_id].jobs.append(j.id)

    # 2. predicted: at-risk machines without a job
    modes = {fm.id: fm for fm in session.scalars(select(FailureMode))}
    for mid, ha in latest_assessments(session).items():
        if mid in busy_machines or ha.failure_mode_id is None or ha.p_failure_30d < 0.05:
            continue
        m = session.get(Machine, mid)
        rul = ha.rul_days if ha.rul_days is not None else 14
        w = min(int(rul // 7), PREDICTION_WEEKS - 1)
        for part, qty in required_parts(session, m.model, modes[ha.failure_mode_id]) or []:
            out[part.id].predicted[w] += ha.p_failure_30d * qty

    # 3. baseline wear beyond the prediction horizon
    rates = failure_rates(session, now)
    by_code = {fm.code: fm for fm in modes.values()}
    model_cache: dict[tuple[int, str], list] = {}
    for m in session.scalars(select(Machine)):
        weekly_h = weekly_operating_hours(m.usage_schedule.weekly_hours)
        for code, rate in rates.items():
            key = (m.model_id, code)
            if key not in model_cache:
                model = session.get(MachineModel, m.model_id)
                model_cache[key] = required_parts(session, model, by_code[code]) or []
            for part, qty in model_cache[key]:
                for w in range(PREDICTION_WEEKS, WEEKS):
                    out[part.id].baseline[w] += rate * weekly_h * qty
    return out


def week_starts(now: datetime) -> list[datetime]:
    return [now + timedelta(days=7 * w) for w in range(WEEKS)]
