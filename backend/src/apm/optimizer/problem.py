"""Build the weekly planning problem from the database.

Inputs: latest health assessment per machine, machines and customers, usage schedules,
blackout windows, technicians and absences, spare part stock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apm.catalog import required_parts
from apm.db.models import (
    BlackoutWindow,
    FailureMode,
    HealthAssessment,
    JobStatus,
    Machine,
    MachineStatus,
    MaintenanceJob,
    Part,
)
from apm.db.models import Technician as TechnicianRow
from apm.optimizer.model import (
    CRITICALITY_FACTOR,
    DAY,
    EMERGENCY_CALLOUT,
    MAX_OVERTIME_END,
    SATURDAY,
    SATURDAY_PREMIUM,
    TIER_WEIGHT,
    WORKDAY,
    PlanningJob,
    Shift,
    Technician,
)

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
CORRECTIVE_DURATION_MIN = 240  # diagnosis + repair of an unknown fault


@dataclass(frozen=True)
class AssessmentInput:
    """What the planner needs from a health assessment."""

    machine_id: int
    p_fail_7d: float
    p_fail_30d: float
    failure_mode: str | None  # failure mode code; None if unknown / healthy
    rul_days: float | None
    down: bool


def breakdown_chance_per_day(ha: AssessmentInput) -> float:
    """Chance per day that a machine at risk breaks down while it waits for its visit.

    The planning week is short, so this is the 7-day probability spread over the week. If the
    remaining life ends within the week although the 7-day probability is low, the two
    estimates disagree; then half of the 30-day probability counts, to be on the safe side.
    """
    p = ha.p_fail_7d
    if ha.rul_days is not None and ha.rul_days < 7:
        p = max(p, 0.5 * ha.p_fail_30d)
    return p / 7


@dataclass
class Problem:
    plan_start: datetime
    horizon_days: int
    jobs: list[PlanningJob]
    technicians: list[Technician]
    shifts: list[Shift]

    @property
    def horizon(self) -> int:
        return self.horizon_days * DAY


def _minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def production_intervals(weekly: dict, plan_start: datetime, days: int) -> list[tuple[int, int]]:
    out = []
    for d in range(days):
        name = _DAYS[(plan_start + timedelta(days=d)).weekday()]
        for a, b in weekly.get(name, []):
            out.append((d * DAY + _minutes(a), d * DAY + _minutes(b)))
    # merge touching intervals (e.g. 24/7 across midnight)
    merged: list[tuple[int, int]] = []
    for a, b in sorted(out):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def operating_share(weekly: dict) -> float:
    """Share of the week in which the machine is scheduled to run (24/7 = 1)."""
    minutes = sum(_minutes(b) - _minutes(a) for day in weekly.values() for a, b in day)
    return minutes / (7 * DAY)


def _days_overlapping(start: datetime, end: datetime, plan_start: datetime, days: int) -> set[int]:
    return {
        d
        for d in range(days)
        if start < plan_start + timedelta(days=d + 1) and end > plan_start + timedelta(days=d)
    }


def build_shifts(techs: list[Technician], plan_start: datetime, days: int) -> list[Shift]:
    shifts = []
    for t in techs:
        for d in range(days):
            if d in t.absent_days:
                continue
            weekday = (plan_start + timedelta(days=d)).weekday()
            if weekday < 5:
                a, b = WORKDAY
                shifts.append(Shift(t.id, d, d * DAY + a, d * DAY + b, d * DAY + MAX_OVERTIME_END,
                                    0.0))  # fmt: skip
            elif weekday == 5:
                a, b = SATURDAY
                shifts.append(Shift(t.id, d, d * DAY + a, d * DAY + b, d * DAY + b,
                                    SATURDAY_PREMIUM, saturday=True))  # fmt: skip
    return shifts


def assessments_from_frame(frame) -> list[AssessmentInput]:
    """Convert analyzer output (``predict_fleet``) into planner inputs."""
    out = []
    for r in frame.itertuples():
        mode = None if r.failure_mode in ("NONE", "DOWN") else r.failure_mode
        rul = None if r.rul_days != r.rul_days else float(r.rul_days)  # NaN -> None
        out.append(AssessmentInput(int(r.machine_id), float(r.p_fail_7d), float(r.p_fail_30d),
                                   mode, rul, bool(r.down_now)))  # fmt: skip
    return out


def assessments_from_db(session: Session) -> list[AssessmentInput]:
    modes = {fm.id: fm.code for fm in session.scalars(select(FailureMode))}
    repaired = {}
    for j in session.scalars(select(MaintenanceJob).where(MaintenanceJob.status == JobStatus.DONE)):
        if j.completed_at:
            repaired[j.machine_id] = max(j.completed_at, repaired.get(j.machine_id, j.completed_at))
    out = []
    for mid, ha in latest_assessments(session).items():
        if mid in repaired and repaired[mid] > ha.ts:
            continue  # repaired since: the assessment is outdated
        m = session.get(Machine, mid)
        out.append(AssessmentInput(mid, ha.p_failure_7d, ha.p_failure_30d,
                                   modes.get(ha.failure_mode_id), ha.rul_days,
                                   m.status == MachineStatus.DOWN))  # fmt: skip
    return out


def latest_assessments(session: Session) -> dict[int, HealthAssessment]:
    latest_ts = (
        select(HealthAssessment.machine_id, func.max(HealthAssessment.ts).label("ts"))
        .group_by(HealthAssessment.machine_id)
        .subquery()
    )
    rows = session.scalars(
        select(HealthAssessment)
        .join(
            latest_ts,
            (HealthAssessment.machine_id == latest_ts.c.machine_id)
            & (HealthAssessment.ts == latest_ts.c.ts),
        )
        .order_by(HealthAssessment.id)
    ).all()
    return {r.machine_id: r for r in rows}  # last one wins if several share the ts


def build_problem(
    session: Session,
    plan_start: datetime,
    horizon_days: int = 6,
    p30_threshold: float = 0.5,
    assessments: list[AssessmentInput] | None = None,
) -> Problem:
    """Jobs for all machines that are down or at risk. ``assessments`` default to the
    latest stored HealthAssessments."""
    techs = []
    for t in session.scalars(select(TechnicianRow).order_by(TechnicianRow.id)):
        absent = set()
        for a in t.absences:
            absent |= _days_overlapping(a.start, a.end, plan_start, horizon_days)
        techs.append(Technician(t.id, t.name, t.lat, t.lon, frozenset(t.skills),
                                t.hourly_cost_chf, frozenset(absent)))  # fmt: skip

    modes = {fm.code: fm for fm in session.scalars(select(FailureMode))}
    blackouts = session.scalars(select(BlackoutWindow)).all()
    assessments_given = assessments is not None
    if assessments is None:
        assessments = assessments_from_db(session)
    # Jobs the customer already confirmed are fixed appointments: no new job for those
    # machines, and the planner routes around them.
    # Agent priority adjustments apply to live planning only, not to replays of past
    # weeks (benchmark / evaluation pass their own assessments).
    adjustments = {} if assessments_given else active_adjustments(session)
    confirmed = confirmed_jobs(session, plan_start, horizon_days)
    committed = {j.machine_id for j in confirmed}
    candidates = []
    for ha in assessments:
        if ha.machine_id in committed:
            continue
        if not ha.down and (ha.p_fail_30d < p30_threshold or ha.failure_mode is None):
            continue
        candidates.append((session.get(Machine, ha.machine_id), ha, ha.down))

    jobs = []
    for m, ha, down in candidates:
        c = m.site.customer
        crit = CRITICALITY_FACTOR[m.criticality]
        tier = TIER_WEIGHT[c.contract_tier.value]
        loss_per_min = c.downtime_cost_chf_per_h * crit / 60
        blocked, hard = set(), set()
        for b in blackouts:
            applies = (
                b.customer_id == c.id
                and (b.site_id in (None, m.site_id))
                and (b.machine_id in (None, m.id))
            )
            if applies:
                days = _days_overlapping(b.start, b.end, plan_start, horizon_days)
                blocked |= days
                if b.strict:
                    hard |= days
        weekly = m.usage_schedule.weekly_hours
        production = production_intervals(weekly, plan_start, horizon_days)
        # Downtime only costs production while the plant would be running.
        loss_per_downtime_h = loss_per_min * 60 * operating_share(weekly)

        if down:
            fm, duration, skill, parts = None, CORRECTIVE_DURATION_MIN, None, []
            waiting = tier * loss_per_min
            impact = loss_per_downtime_h * c.sla_response_hours + EMERGENCY_CALLOUT
            priority = tier * impact
            rul = 0.0
            who = f"{c.name}, {c.contract_tier.value}, criticality {m.criticality}"
            reason = f"Machine down: losing ~{loss_per_min * 60:,.0f} CHF/h ({who})."
        else:
            fm = modes[ha.failure_mode]
            duration = int(fm.repair_duration_h * 60)
            skill = fm.required_skill.value
            parts = [(p.id, p.sku, q) for p, q in (required_parts(session, m.model, fm) or [])]
            impact = loss_per_downtime_h * (c.sla_response_hours + fm.repair_duration_h)
            impact += EMERGENCY_CALLOUT
            risk = 0.6 * ha.p_fail_7d + 0.4 * ha.p_fail_30d
            priority = tier * impact * risk
            rul = ha.rul_days
            waiting = tier * impact * breakdown_chance_per_day(ha) / DAY
            who = f"{c.name}, {c.contract_tier.value}, criticality {m.criticality}"
            reason = (
                f"{fm.name}: P(failure) {ha.p_fail_7d:.0%} in 7 d, {ha.p_fail_30d:.0%} in 30 d; "
                f"a breakdown would cost ~{impact:,.0f} CHF ({who})."
            )
        factor, agent_reason = adjustments.get(m.id, (1.0, None))
        if factor != 1.0:
            priority *= factor
            waiting *= factor
            reason += f" Agent priority ×{factor:.2f}: {agent_reason}"
        code_red = m.criticality == 3 and (down or ha.p_fail_7d >= 0.6)
        deadline = None
        if rul is not None and not down and rul < horizon_days:
            deadline = max(0, math.floor(rul) - 1)
        jobs.append(PlanningJob(
            key=f"M{m.id}-{fm.code if fm else 'CORRECTIVE'}",
            machine_id=m.id, customer=c.name, contract_tier=c.contract_tier.value,
            lat=m.site.lat, lon=m.site.lon,
            kind="corrective" if down else "predictive",
            failure_mode=fm.code if fm else None, skill=skill, duration=duration,
            parts=parts, earliest_day=0, deadline_day=deadline, blocked_days=frozenset(blocked),
            production=production, p_fail_7d=ha.p_fail_7d, p_fail_30d=ha.p_fail_30d,
            rul_days=rul, impact_chf=impact, priority_chf=priority,
            waiting_cost_per_min=waiting, production_loss_per_min=loss_per_min,
            is_code_red=code_red, machine_down=down, reason=reason,
            hard_blocked_days=frozenset(hard), agent_factor=factor, agent_reason=agent_reason,
        ))  # fmt: skip

    reserve_parts(session, jobs)
    jobs += [_fixed_job(session, j, plan_start, horizon_days, modes) for j in confirmed]
    jobs.sort(key=lambda j: -j.priority_chf)
    return Problem(plan_start, horizon_days, jobs, techs,
                   build_shifts(techs, plan_start, horizon_days))  # fmt: skip


def active_adjustments(session: Session) -> dict[int, tuple[float, str]]:
    """Active agent priority factors per machine (latest wins)."""
    from apm.db.models import PriorityAdjustment

    rows = session.scalars(
        select(PriorityAdjustment)
        .where(PriorityAdjustment.active.is_(True))
        .order_by(PriorityAdjustment.id)
    ).all()
    return {r.machine_id: (r.factor, r.reason) for r in rows}


def confirmed_jobs(session: Session, plan_start: datetime, days: int) -> list[MaintenanceJob]:
    """Confirmed jobs with a slot inside the planning horizon."""
    end = plan_start + timedelta(days=days)
    return session.scalars(
        select(MaintenanceJob).where(
            MaintenanceJob.status == JobStatus.CONFIRMED,
            MaintenanceJob.scheduled_start >= plan_start,
            MaintenanceJob.scheduled_start < end,
            MaintenanceJob.technician_id.is_not(None),
        )
    ).all()


def _fixed_job(session, row: MaintenanceJob, plan_start, days, modes) -> PlanningJob:
    m = session.get(Machine, row.machine_id)
    c = m.site.customer
    fm = next((f for f in modes.values() if f.id == row.failure_mode_id), None)
    start = int((row.scheduled_start - plan_start).total_seconds() // 60)
    return PlanningJob(
        key=f"CONFIRMED-{row.id}", machine_id=m.id, customer=c.name,
        contract_tier=c.contract_tier.value, lat=m.site.lat, lon=m.site.lon,
        kind="confirmed", failure_mode=fm.code if fm else None, skill=None,
        duration=int(round(row.estimated_duration_h * 60)), parts=[], earliest_day=0,
        deadline_day=None, blocked_days=frozenset(),
        production=production_intervals(m.usage_schedule.weekly_hours, plan_start, days),
        p_fail_7d=0.0, p_fail_30d=0.0, rul_days=None, impact_chf=0.0,
        priority_chf=row.priority_score, waiting_cost_per_min=0.0,
        production_loss_per_min=c.downtime_cost_chf_per_h
        * CRITICALITY_FACTOR[m.criticality] / 60,
        is_code_red=row.is_code_red, machine_down=m.status == MachineStatus.DOWN,
        reason="Confirmed by the customer.", fixed_tech_id=row.technician_id,
        fixed_start=start, job_id=row.id,
    )  # fmt: skip


def reserve_parts(session: Session, jobs: list[PlanningJob]) -> None:
    """Reserve stock in priority order. Jobs without stock wait for the part's lead time."""
    stock = {p.id: p.stock_qty for p in session.scalars(select(Part))}
    for job in sorted(jobs, key=lambda j: -j.priority_chf):
        for part_id, sku, qty in job.parts:
            if stock[part_id] >= qty:
                stock[part_id] -= qty
            else:
                part = session.get(Part, part_id)
                job.earliest_day = max(job.earliest_day, part.lead_time_days)
                job.shortages.append(f"{sku} (need {qty}, lead time {part.lead_time_days} d)")
