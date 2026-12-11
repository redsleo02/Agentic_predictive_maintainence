"""Persist a plan as MaintenanceJob rows (+ reserved parts).

Re-planning rules:
- Confirmed (and later) jobs are never touched; the planner treats them as fixed. Exception:
  if their technician is absent that day, they are re-opened (``release_absent``).
- An open job whose machine, failure mode, slot and technician are unchanged keeps its row,
  so notifications already sent for it stay valid.
- Other open jobs are replaced. Their unsent drafts are deleted; notifications already sent
  are detached from the job and marked expired (the customer sees them as superseded).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from apm.db.models import (
    FailureMode,
    JobPart,
    JobStatus,
    JobType,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    Skill,
    TechnicianAbsence,
)
from apm.optimizer.model import Plan, PlanningJob
from apm.optimizer.problem import Problem, confirmed_jobs

OPEN = [JobStatus.PROPOSED, JobStatus.SCHEDULED]


def store_plan(session: Session, problem: Problem, plan: Plan) -> list[MaintenanceJob]:
    modes = {fm.code: fm.id for fm in session.scalars(select(FailureMode))}
    visits = {v.job_key: v for v in plan.visits}
    existing = session.scalars(select(MaintenanceJob).where(MaintenanceJob.status.in_(OPEN))).all()
    by_slot = {
        (j.machine_id, j.failure_mode_id, j.scheduled_start, j.technician_id): j
        for j in existing
        if j.status == JobStatus.SCHEDULED
    }
    kept: set[int] = set()
    stored = []
    for job in problem.jobs:
        if job.fixed:
            continue  # confirmed appointment, already stored
        v = visits.get(job.key)
        fm_id = modes.get(job.failure_mode) if job.failure_mode else None
        start = plan.at(v.start) if v else None
        row = by_slot.get((job.machine_id, fm_id, start, v.tech_id if v else None)) if v else None
        if row is not None and row.id not in kept:
            kept.add(row.id)
        else:
            row = MaintenanceJob(machine_id=job.machine_id, created_at=problem.plan_start)
            session.add(row)
        _fill(row, job, fm_id, problem, plan, v)
        session.flush()
        session.execute(delete(JobPart).where(JobPart.job_id == row.id))
        missing = {s.split(" ")[0] for s in job.shortages}
        for part_id, sku, qty in job.parts:
            session.add(JobPart(job_id=row.id, part_id=part_id, quantity=qty,
                                available=sku not in missing))  # fmt: skip
        stored.append(row)

    replaced = [j.id for j in existing if j.id not in kept]
    if replaced:
        session.execute(delete(JobPart).where(JobPart.job_id.in_(replaced)))
        session.execute(
            delete(Notification).where(
                Notification.job_id.in_(replaced),
                Notification.status == NotificationStatus.PENDING,
            )
        )
        for n in session.scalars(select(Notification).where(Notification.job_id.in_(replaced))):
            if n.status == NotificationStatus.SENT:
                n.status = NotificationStatus.EXPIRED
            n.job_id = None
        session.flush()
        session.execute(delete(MaintenanceJob).where(MaintenanceJob.id.in_(replaced)))
    session.flush()
    return stored


def release_absent(session: Session, plan_start: datetime, days: int) -> list[int]:
    """Re-open confirmed appointments whose technician is absent that day, so that the planner
    can give them to somebody else. The customer has to be asked again."""
    released = []
    for job in confirmed_jobs(session, plan_start, days):
        absences = session.scalars(
            select(TechnicianAbsence).where(
                TechnicianAbsence.technician_id == job.technician_id,
                TechnicianAbsence.start < job.scheduled_end,
                TechnicianAbsence.end > job.scheduled_start,
            )
        ).first()
        if absences is None:
            continue
        job.status = JobStatus.SCHEDULED
        for n in session.scalars(select(Notification).where(Notification.job_id == job.id)):
            n.status = NotificationStatus.EXPIRED
        released.append(job.id)
    session.flush()
    return released


def _fill(row: MaintenanceJob, job: PlanningJob, fm_id, problem: Problem, plan: Plan, v) -> None:
    row.failure_mode_id = fm_id
    row.job_type = (JobType.EMERGENCY if job.is_code_red else
                    JobType.CORRECTIVE if job.machine_down else JobType.PREDICTIVE)  # fmt: skip
    row.status = JobStatus.SCHEDULED if v else JobStatus.PROPOSED
    row.priority_score = round(job.priority_chf, 2)
    row.is_code_red = job.is_code_red
    row.required_skill = Skill(job.skill) if job.skill else Skill.BASIC_SERVICE
    row.estimated_duration_h = job.duration / 60
    row.due_by = (problem.plan_start + timedelta(days=job.rul_days)
                  if job.rul_days is not None else None)  # fmt: skip
    row.scheduled_start = plan.at(v.start) if v else None
    row.scheduled_end = plan.at(v.end) if v else None
    row.technician_id = v.tech_id if v else None
    row.priority_reason = job.reason + (
        f" Parts missing: {', '.join(job.shortages)}." if job.shortages else ""
    )
    row.needs_customer_approval = bool(v and v.day in job.blocked_days)
    row.agent_factor = job.agent_factor
    row.agent_reason = job.agent_reason
