"""Persist a plan as MaintenanceJob rows (+ reserved parts)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
)
from apm.optimizer.model import Plan
from apm.optimizer.problem import Problem


def store_plan(session: Session, problem: Problem, plan: Plan) -> list[MaintenanceJob]:
    """Replace all not-yet-confirmed jobs with the new plan."""
    open_jobs = select(MaintenanceJob.id).where(
        MaintenanceJob.status.in_([JobStatus.PROPOSED, JobStatus.SCHEDULED])
    )
    session.execute(delete(JobPart).where(JobPart.job_id.in_(open_jobs)))
    # Unsent notification drafts refer to the old plan and become stale.
    session.execute(
        delete(Notification).where(
            Notification.job_id.in_(open_jobs),
            Notification.status == NotificationStatus.PENDING,
        )
    )
    session.execute(
        delete(MaintenanceJob).where(
            MaintenanceJob.status.in_([JobStatus.PROPOSED, JobStatus.SCHEDULED])
        )
    )
    modes = {fm.code: fm.id for fm in session.scalars(select(FailureMode))}
    visits = {v.job_key: v for v in plan.visits}
    now = datetime.now(UTC).replace(tzinfo=None)
    stored = []
    for job in problem.jobs:
        v = visits.get(job.key)
        row = MaintenanceJob(
            machine_id=job.machine_id,
            failure_mode_id=modes.get(job.failure_mode) if job.failure_mode else None,
            job_type=(JobType.EMERGENCY if job.is_code_red else
                      JobType.CORRECTIVE if job.machine_down else JobType.PREDICTIVE),
            status=JobStatus.SCHEDULED if v else JobStatus.PROPOSED,
            priority_score=round(job.priority_eur, 2),
            is_code_red=job.is_code_red,
            required_skill=Skill(job.skill) if job.skill else Skill.BASIC_SERVICE,
            estimated_duration_h=job.duration / 60,
            due_by=(problem.plan_start + timedelta(days=job.rul_days)
                    if job.rul_days is not None else None),
            scheduled_start=plan.at(v.start) if v else None,
            scheduled_end=plan.at(v.end) if v else None,
            technician_id=v.tech_id if v else None,
            priority_reason=job.reason + (
                f" Parts missing: {', '.join(job.shortages)}." if job.shortages else ""),
            needs_customer_approval=bool(v and v.day in job.blocked_days),
            created_at=now,
        )  # fmt: skip
        session.add(row)
        session.flush()
        missing = {sku for s in job.shortages for sku in [s.split(" ")[0]]}
        for part_id, sku, qty in job.parts:
            session.add(JobPart(job_id=row.id, part_id=part_id, quantity=qty,
                                available=sku not in missing))  # fmt: skip
        stored.append(row)
    session.flush()
    return stored
