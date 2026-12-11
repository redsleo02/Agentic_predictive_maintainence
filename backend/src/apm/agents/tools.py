"""Tools the maintenance agent can call.

Every tool is a plain function ``fn(ctx, **input) -> dict`` plus a JSON schema. Read
tools only query the database. Write tools change planning inputs (absences, blackouts),
re-run the optimizer, or create *proposals* for humans (purchase orders, customer
notification drafts); nothing is ordered or sent by the agent itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apm.db.models import (
    AgentDiagnosis,
    BlackoutWindow,
    Customer,
    FailureMode,
    JobPart,
    JobStatus,
    Machine,
    MachineStatus,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    OrderStatus,
    Part,
    PriorityAdjustment,
    PurchaseOrder,
    Technician,
    TechnicianAbsence,
)
from apm.optimizer.problem import latest_assessments
from apm.optimizer.record import plan_week


class ToolError(Exception):
    """Raised for bad input; the message is shown to the agent so it can recover."""


@dataclass
class ToolContext:
    session: Session
    now: datetime  # simulated "now" (start of the planning week)
    planner_time_limit_s: int = 10
    # Set by the runner while a run is active: the agent itself (for delegation to
    # sub-agents) and the id of the current run (for traceability of written records).
    runner: Any = None
    run_id: int | None = None
    # Customer chat: the customer the conversation belongs to (scopes every tool).
    customer_id: int | None = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict[str, Any]
    fn: Callable[..., dict]
    writes: bool = False

    def schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "strict": True,
            "input_schema": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.properties),
                "additionalProperties": False,
            },
        }


# --------------------------------------------------------------------------- helpers


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as e:
        raise ToolError(f"{field} must be a date like 2026-12-03, got {value!r}") from e


def _find_one(session: Session, model, column, name: str, what: str):
    rows = session.scalars(select(model).where(func.lower(column).contains(name.lower()))).all()
    if not rows:
        raise ToolError(f"No {what} matches {name!r}")
    if len(rows) > 1:
        options = ", ".join(sorted(getattr(r, column.key) for r in rows))
        raise ToolError(f"{name!r} matches several {what}s: {options}. Be more specific.")
    return rows[0]


def _midnight(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time())


def _fmt(dt: datetime | None) -> str | None:
    return dt.strftime("%a %Y-%m-%d %H:%M") if dt else None


def _job_dict(session: Session, j: MaintenanceJob) -> dict:
    m = session.get(Machine, j.machine_id)
    fm = session.get(FailureMode, j.failure_mode_id) if j.failure_mode_id else None
    tech = session.get(Technician, j.technician_id) if j.technician_id else None
    parts = [
        {"sku": session.get(Part, jp.part_id).sku, "qty": jp.quantity, "available": jp.available}
        for jp in session.scalars(select(JobPart).where(JobPart.job_id == j.id))
    ]
    return {
        "job_id": j.id,
        "machine_id": m.id,
        "customer": m.site.customer.name,
        "contract_tier": m.site.customer.contract_tier.value,
        "site": m.site.city,
        "type": j.job_type.value,
        "status": j.status.value,
        "failure_mode": fm.name if fm else "unknown fault (machine down)",
        "priority_chf": round(j.priority_score),
        "code_red": j.is_code_red,
        "duration_h": j.estimated_duration_h,
        "predicted_failure": _fmt(j.due_by),
        "scheduled_start": _fmt(j.scheduled_start),
        "scheduled_end": _fmt(j.scheduled_end),
        "technician": tech.name if tech else None,
        "needs_customer_approval": j.needs_customer_approval,
        "parts": parts,
        "reason": j.priority_reason,
        "agent_factor": j.agent_factor if j.agent_factor not in (None, 1.0) else None,
        "agent_reason": j.agent_reason,
    }


def latest_diagnosis(session: Session, machine_id: int) -> AgentDiagnosis | None:
    return session.scalars(
        select(AgentDiagnosis)
        .where(AgentDiagnosis.machine_id == machine_id)
        .order_by(AgentDiagnosis.id.desc())
    ).first()


def diagnosis_dict(
    d: AgentDiagnosis | None, current_assessment_id: int | None = None
) -> dict | None:
    if d is None:
        return None
    return {
        "failure_mode": d.failure_mode,
        "agrees_with_model": d.agrees_with_model,
        "confidence": d.confidence,
        "summary": d.summary,
        "evidence": d.evidence,
        "recommended_action": d.recommended_action,
        "customer_summary": d.customer_summary,
        "created_at": _fmt(d.created_at),
        "run_id": d.run_id,
        "is_current": current_assessment_id is None or d.assessment_id == current_assessment_id,
    }


# --------------------------------------------------------------------------- read tools


def get_fleet_overview(ctx: ToolContext) -> dict:
    s = ctx.session
    assessments = latest_assessments(s)
    if not assessments:
        raise ToolError("No health assessments yet. Run `apm assess` first.")
    modes = {fm.id: fm.name for fm in s.scalars(select(FailureMode))}
    down, at_risk = [], []
    for mid, ha in sorted(assessments.items(), key=lambda kv: -kv[1].p_failure_30d):
        m = s.get(Machine, mid)
        row = {
            "machine_id": mid,
            "customer": m.site.customer.name,
            "criticality": m.criticality,
            "health": ha.health_score,
            "p_fail_7d": round(ha.p_failure_7d, 2),
            "p_fail_30d": round(ha.p_failure_30d, 2),
            "likely_failure": modes.get(ha.failure_mode_id),
            "rul_days": None if ha.rul_days is None else round(ha.rul_days, 1),
            "explanation": ha.explanation,
        }
        d = latest_diagnosis(s, mid)
        row["agent_diagnosis"] = None if d is None else {
            "failure_mode": d.failure_mode, "confidence": d.confidence,
            "is_current": d.assessment_id == ha.id,
        }  # fmt: skip
        if m.status == MachineStatus.DOWN:
            down.append(row)
        elif ha.p_failure_30d >= 0.3:
            at_risk.append(row)
    jobs = s.scalars(select(MaintenanceJob)).all()
    return {
        "now": _fmt(ctx.now),
        "machines": len(assessments),
        "machines_down": down,
        "machines_at_risk": at_risk[:15],
        "healthy_machines": len(assessments) - len(down) - len(at_risk),
        "open_jobs": {
            st.value: sum(j.status == st for j in jobs)
            for st in (JobStatus.PROPOSED, JobStatus.SCHEDULED, JobStatus.CONFIRMED)
        },
    }


def get_machine_details(ctx: ToolContext, machine_id: int) -> dict:
    s = ctx.session
    m = s.get(Machine, machine_id)
    if m is None:
        raise ToolError(f"Machine {machine_id} does not exist")
    c = m.site.customer
    ha = latest_assessments(s).get(machine_id)
    fm = s.get(FailureMode, ha.failure_mode_id) if ha and ha.failure_mode_id else None
    blackouts = [
        {
            "start": str(b.start.date()),
            "last_day": str((b.end - timedelta(days=1)).date()),
            "reason": b.reason,
        }
        for b in c.blackout_windows
        if b.end > ctx.now and b.site_id in (None, m.site_id) and b.machine_id in (None, m.id)
    ]
    jobs = s.scalars(select(MaintenanceJob).where(MaintenanceJob.machine_id == m.id)).all()
    return {
        "machine_id": m.id,
        "serial": m.serial,
        "model": m.model.name,
        "status": m.status.value,
        "annual_fee_chf": m.annual_fee_chf,
        "criticality": m.criticality,
        "running_hours": m.running_hours,
        "installed": str(m.install_date),
        "usage_pattern": m.usage_schedule.pattern,
        "site": {"city": m.site.city, "name": m.site.name},
        "customer": {
            "name": c.name,
            "industry": c.industry,
            "contract_tier": c.contract_tier.value,
            "annual_contract_value_chf": c.annual_contract_value_chf,
            "sla_response_hours": c.sla_response_hours,
            "downtime_cost_chf_per_h": c.downtime_cost_chf_per_h,
        },
        "assessment": None if ha is None else {
            "health": ha.health_score,
            "p_fail_7d": round(ha.p_failure_7d, 2),
            "p_fail_30d": round(ha.p_failure_30d, 2),
            "likely_failure": fm.name if fm else None,
            "rul_days": ha.rul_days,
            "explanation": ha.explanation,
            "model": ha.model_version,
        },
        "agent_diagnosis": diagnosis_dict(latest_diagnosis(s, m.id), ha.id if ha else None),
        "upcoming_blackouts": blackouts,
        "jobs": [_job_dict(s, j) for j in jobs],
    }  # fmt: skip


def list_jobs(ctx: ToolContext, status: str | None) -> dict:
    q = select(MaintenanceJob).order_by(MaintenanceJob.priority_score.desc())
    if status:
        q = q.where(MaintenanceJob.status == JobStatus(status))
    return {"jobs": [_job_dict(ctx.session, j) for j in ctx.session.scalars(q)]}


def get_technicians(ctx: ToolContext) -> dict:
    s = ctx.session
    week_end = ctx.now + timedelta(days=7)
    out = []
    for t in s.scalars(select(Technician).order_by(Technician.id)):
        jobs = s.scalars(
            select(MaintenanceJob)
            .where(MaintenanceJob.technician_id == t.id)
            .order_by(MaintenanceJob.scheduled_start)
        ).all()
        out.append({
            "name": t.name,
            "home_base": t.home_base_city,
            "skills": t.skills,
            "absences": [
                {"start": str(a.start.date()), "end": str((a.end - timedelta(days=1)).date()),
                 "reason": a.reason}
                for a in t.absences if a.end > ctx.now and a.start < week_end + timedelta(days=30)
            ],
            "assigned_jobs": [
                {"job_id": j.id, "machine_id": j.machine_id, "start": _fmt(j.scheduled_start),
                 "end": _fmt(j.scheduled_end)}
                for j in jobs
            ],
        })  # fmt: skip
    return {"technicians": out}


def check_parts(ctx: ToolContext, sku: str | None) -> dict:
    s = ctx.session
    reserved = dict(
        s.execute(
            select(JobPart.part_id, func.sum(JobPart.quantity))
            .join(MaintenanceJob, MaintenanceJob.id == JobPart.job_id)
            .where(
                MaintenanceJob.status.in_(
                    [JobStatus.PROPOSED, JobStatus.SCHEDULED, JobStatus.CONFIRMED]
                )
            )  # fmt: skip
            .group_by(JobPart.part_id)
        ).all()
    )
    on_order = dict(
        s.execute(
            select(PurchaseOrder.part_id, func.sum(PurchaseOrder.quantity))
            .where(
                PurchaseOrder.status.in_(
                    [OrderStatus.PROPOSED, OrderStatus.APPROVED, OrderStatus.ORDERED]
                )
            )  # fmt: skip
            .group_by(PurchaseOrder.part_id)
        ).all()
    )
    q = select(Part).order_by(Part.sku)
    if sku:
        q = q.where(func.lower(Part.sku).contains(sku.lower()))
    rows = []
    for p in s.scalars(q):
        free = p.stock_qty - reserved.get(p.id, 0)
        row = {
            "sku": p.sku, "name": p.name, "stock": p.stock_qty,
            "reserved_for_jobs": int(reserved.get(p.id, 0)), "free": int(free),
            "safety_stock": p.safety_stock, "reorder_point": p.reorder_point,
            "lead_time_days": p.lead_time_days, "on_order": int(on_order.get(p.id, 0)),
            "unit_cost_chf": p.unit_cost_chf,
        }  # fmt: skip
        if sku or free + row["on_order"] < p.reorder_point:
            rows.append(row)
    if sku and not rows:
        raise ToolError(f"No part matches {sku!r}")
    short = [
        {"job_id": j.id, "machine_id": j.machine_id, "sku": s.get(Part, jp.part_id).sku}
        for jp in s.scalars(select(JobPart).where(JobPart.available.is_(False)))
        for j in [s.get(MaintenanceJob, jp.job_id)]
    ]
    return {
        "parts": rows,
        "note": None if sku else "Only parts below their reorder point are listed.",
        "jobs_waiting_for_parts": short,
    }


# --------------------------------------------------------------------------- write tools


def _message_status(s: Session, job_id: int) -> str | None:
    """ "draft" or "sent" if the customer message for this job exists, else None."""
    statuses = s.scalars(select(Notification.status).where(Notification.job_id == job_id)).all()
    if NotificationStatus.SENT in statuses or NotificationStatus.ACCEPTED in statuses:
        return "sent"
    return "draft" if NotificationStatus.PENDING in statuses else None


def run_planner(ctx: ToolContext) -> dict:
    s = ctx.session
    problem, _, opt, naive = plan_week(s, ctx.now, 6, ctx.planner_time_limit_s)
    if not problem.jobs:
        return {"message": "No machine needs maintenance this week.", "scheduled": []}
    jobs = s.scalars(
        select(MaintenanceJob).order_by(
            MaintenanceJob.scheduled_start.is_(None), MaintenanceJob.scheduled_start
        )  # fmt: skip
    ).all()
    return {
        "scheduled": [_job_dict(s, j) for j in jobs if j.status == JobStatus.SCHEDULED],
        "not_scheduled": [_job_dict(s, j) for j in jobs if j.status == JobStatus.PROPOSED],
        "jobs_needing_a_customer_message": [
            j.id for j in jobs if j.status == JobStatus.SCHEDULED and not _message_status(s, j.id)
        ],
        "kpis": {
            "jobs_scheduled": f"{opt.jobs_scheduled}/{opt.jobs_total}",
            "production_stop_h": round(opt.production_stop_h, 1),
            "share_in_idle_windows": round(opt.in_idle_window, 2)
            if opt.in_idle_window == opt.in_idle_window
            else None,
            "travel_km": round(opt.travel_km),
            "total_expected_cost_chf": round(opt.total_cost),
            "naive_dispatch_total_cost_chf": round(naive.total_cost),
        },
    }


def plan_parts_orders(ctx: ToolContext) -> dict:
    from apm.parts import plan_orders

    orders = plan_orders(ctx.session, ctx.now, created_by="agent")
    return {
        "created": [
            {"purchase_order_id": po.id, "sku": ctx.session.get(Part, po.part_id).sku,
             "quantity": po.quantity, "status": po.status.value, "reason": po.reason}
            for po in orders
        ],
        "note": "Orders below 500 CHF are approved automatically and go to SAP with the next "
                "sync; larger ones wait for approval.",
    }  # fmt: skip


def add_technician_absence(
    ctx: ToolContext, technician_name: str, start_date: str, end_date: str, reason: str
) -> dict:
    s = ctx.session
    t = _find_one(s, Technician, Technician.name, technician_name, "technician")
    start, end = _parse_date(start_date, "start_date"), _parse_date(end_date, "end_date")
    if end < start:
        raise ToolError("end_date is before start_date")
    s.add(TechnicianAbsence(technician=t, reason=reason, start=_midnight(start),
                            end=_midnight(end + timedelta(days=1))))  # fmt: skip
    s.flush()
    return {"recorded": f"{t.name} absent {start} to {end} ({reason})",
            "next_step": "Run run_planner to re-plan affected jobs."}  # fmt: skip


def add_customer_blackout(
    ctx: ToolContext,
    customer_name: str,
    start_date: str,
    end_date: str,
    reason: str,
    machine_id: int | None,
) -> dict:
    s = ctx.session
    c = _find_one(s, Customer, Customer.name, customer_name, "customer")
    start, end = _parse_date(start_date, "start_date"), _parse_date(end_date, "end_date")
    if end < start:
        raise ToolError("end_date is before start_date")
    site_id = None
    if machine_id is not None:
        m = s.get(Machine, machine_id)
        if m is None or m.site.customer_id != c.id:
            raise ToolError(f"Machine {machine_id} does not belong to {c.name}")
        site_id = m.site_id
    window = BlackoutWindow(
        customer=c,
        site_id=site_id,
        machine_id=machine_id,
        reason=reason,
        start=_midnight(start),
        end=_midnight(end + timedelta(days=1)),
    )
    s.add(window)
    s.flush()
    scope = f"machine {machine_id}" if machine_id else "all sites"
    return {"recorded": f"No maintenance at {c.name} ({scope}) {start} to {end}: {reason}",
            "next_step": "Run run_planner to re-plan affected jobs."}  # fmt: skip


def propose_purchase_order(ctx: ToolContext, sku: str, quantity: int, reason: str) -> dict:
    s = ctx.session
    if quantity <= 0:
        raise ToolError("quantity must be positive")
    p = _find_one(s, Part, Part.sku, sku, "part")
    delivery = (ctx.now + timedelta(days=p.lead_time_days)).date()
    po = PurchaseOrder(part_id=p.id, quantity=quantity, status=OrderStatus.PROPOSED,
                       reason=reason, created_at=ctx.now, expected_delivery=delivery)  # fmt: skip
    s.add(po)
    s.flush()
    return {"purchase_order_id": po.id, "status": "proposed (needs human approval)",
            "sku": p.sku, "quantity": quantity, "supplier": p.supplier,
            "value_chf": round(quantity * p.unit_cost_chf, 2),
            "expected_delivery_if_approved_today": str(po.expected_delivery)}  # fmt: skip


def draft_customer_notification(ctx: ToolContext, job_id: int, message: str) -> dict:
    s = ctx.session
    j = s.get(MaintenanceJob, job_id)
    if j is None:
        raise ToolError(f"Job {job_id} does not exist")
    if j.status != JobStatus.SCHEDULED:
        raise ToolError(f"Job {job_id} is not scheduled (status {j.status.value})")
    if _message_status(s, j.id) == "sent":
        raise ToolError(f"The customer already has the message for job {job_id} and its slot is "
                        "unchanged; no new draft needed")  # fmt: skip
    info = _job_dict(s, j)
    m = s.get(Machine, j.machine_id)
    urgency = (
        "critical"
        if j.is_code_red
        else ("high" if j.due_by and j.due_by - ctx.now < timedelta(days=7) else "normal")
    )
    payload = {
        "machine": f"{m.model.name} (serial {m.serial}) at {m.site.name}",
        "affected_part": info["failure_mode"],
        "parts": [p["sku"] for p in info["parts"]],
        "urgency": urgency,
        "predicted_duration_h": j.estimated_duration_h,
        "slot": f"{info['scheduled_start']} - {_fmt(j.scheduled_end)[-5:]}",
        "technician": info["technician"],
        "needs_blackout_exception": j.needs_customer_approval,
        "message": message,
        "actions": ["accept", "reschedule"],
    }  # fmt: skip
    n = s.scalars(
        select(Notification).where(
            Notification.job_id == j.id, Notification.status == NotificationStatus.PENDING
        )
    ).first()
    if n is None:
        n = Notification(customer_id=m.site.customer_id, job_id=j.id, channel="email",
                         status=NotificationStatus.PENDING, payload=payload)  # fmt: skip
        s.add(n)
    n.payload = payload  # one draft per job: a new text replaces the old one
    s.flush()
    return {"notification_id": n.id, "status": "draft (not sent)", "payload": payload}


# --------------------------------------------------------------------------- diagnosis tools


def get_sensor_history(ctx: ToolContext, machine_id: int, days: int) -> dict:
    from apm.analysis.data import latest_run, machine_infos
    from apm.analysis.telemetry import load_telemetry, sensor_history

    s = ctx.session
    if s.get(Machine, machine_id) is None:
        raise ToolError(f"Machine {machine_id} does not exist")
    days = max(7, min(int(days), 45))
    info = next(i for i in machine_infos(s) if i.machine_id == machine_id)
    tel = load_telemetry(latest_run(s).telemetry_path)
    return sensor_history(tel, info, ctx.now, days)


def get_service_history(ctx: ToolContext, machine_id: int) -> dict:
    s = ctx.session
    m = s.get(Machine, machine_id)
    if m is None:
        raise ToolError(f"Machine {machine_id} does not exist")
    done = s.scalars(
        select(MaintenanceJob)
        .where(MaintenanceJob.machine_id == machine_id, MaintenanceJob.status == JobStatus.DONE)
        .order_by(MaintenanceJob.completed_at.desc())
    ).all()
    diags = s.scalars(
        select(AgentDiagnosis).where(AgentDiagnosis.machine_id == machine_id)
        .order_by(AgentDiagnosis.id.desc()).limit(5)
    ).all()  # fmt: skip
    return {
        "machine_id": machine_id,
        "running_hours": m.running_hours,
        "service_interval_h": m.model.service_interval_h,
        "installed": str(m.install_date),
        "completed_jobs": [
            {"completed": _fmt(j.completed_at), "type": j.job_type.value,
             "work": (s.get(FailureMode, j.failure_mode_id).name if j.failure_mode_id
                      else "corrective repair")}
            for j in done
        ],
        "previous_diagnoses": [
            {"created": _fmt(d.created_at), "failure_mode": d.failure_mode,
             "confidence": d.confidence, "summary": d.summary}
            for d in diags
        ],
        "note": None if done else "No completed service jobs recorded in the system yet.",
    }  # fmt: skip


def save_diagnosis(
    ctx: ToolContext,
    machine_id: int,
    failure_mode: str,
    agrees_with_model: bool,
    confidence: str,
    summary: str,
    evidence: list[str],
    recommended_action: str,
    customer_summary: str,
) -> dict:
    s = ctx.session
    if s.get(Machine, machine_id) is None:
        raise ToolError(f"Machine {machine_id} does not exist")
    codes = {fm.code for fm in s.scalars(select(FailureMode))} | {"NONE", "UNCLEAR"}
    if failure_mode not in codes:
        raise ToolError(f"failure_mode must be one of {sorted(codes)}")
    if confidence not in ("low", "medium", "high"):
        raise ToolError("confidence must be low, medium or high")
    if not summary.strip() or not customer_summary.strip():
        raise ToolError("summary and customer_summary must not be empty")
    ha = latest_assessments(s).get(machine_id)
    d = AgentDiagnosis(machine_id=machine_id, assessment_id=ha.id if ha else None,
                       run_id=ctx.run_id, created_at=ctx.now, failure_mode=failure_mode,
                       agrees_with_model=agrees_with_model, confidence=confidence,
                       summary=summary.strip(), evidence=[e.strip() for e in evidence if e.strip()],
                       recommended_action=recommended_action.strip(),
                       customer_summary=customer_summary.strip())  # fmt: skip
    s.add(d)
    s.flush()
    return {"diagnosis_id": d.id, "saved": True, "machine_id": machine_id}


# --------------------------------------------------------------------------- priority tool

MIN_FACTOR, MAX_FACTOR = 0.5, 2.0


def adjust_priority(ctx: ToolContext, machine_id: int, factor: float, reason: str) -> dict:
    s = ctx.session
    if s.get(Machine, machine_id) is None:
        raise ToolError(f"Machine {machine_id} does not exist")
    if not MIN_FACTOR <= factor <= MAX_FACTOR:
        raise ToolError(f"factor must be between {MIN_FACTOR} and {MAX_FACTOR}")
    if not reason.strip():
        raise ToolError("Give a reason; it is shown to the dispatcher")
    for old in s.scalars(
        select(PriorityAdjustment).where(
            PriorityAdjustment.machine_id == machine_id, PriorityAdjustment.active.is_(True)
        )
    ):
        old.active = False  # fmt: skip
    if abs(factor - 1.0) < 1e-9:
        s.flush()
        return {"machine_id": machine_id, "factor": 1.0,
                "result": "Agent adjustment removed; the formula priority applies.",
                "next_step": "Run run_planner to apply it."}  # fmt: skip
    s.add(PriorityAdjustment(machine_id=machine_id, factor=round(factor, 2), reason=reason.strip(),
                             run_id=ctx.run_id, created_at=ctx.now, active=True))  # fmt: skip
    s.flush()
    return {"machine_id": machine_id, "factor": round(factor, 2), "reason": reason.strip(),
            "next_step": "Run run_planner to apply it; the factor multiplies the formula "
                         "priority and is shown to the dispatcher with your reason."}  # fmt: skip


FAILURE_CODES = ["BEARING_WEAR", "AIR_FILTER_CLOG", "OIL_DEGRADATION", "OIL_SEPARATOR_CLOG",
                 "INLET_VALVE_LEAK", "MOTOR_OVERHEAT", "COOLER_FOULING", "DRYER_FAILURE",
                 "NONE", "UNCLEAR"]  # fmt: skip


TOOLS: list[Tool] = [
    Tool("get_fleet_overview",
         "Current state of the fleet: machines that are down, machines at risk (failure "
         "probability, likely failure, remaining useful life, explanation) and open job counts.",
         {}, get_fleet_overview),
    Tool("get_machine_details",
         "Everything about one machine: model, status, usage pattern, customer and contract, "
         "latest health assessment, upcoming customer blackout windows and its jobs.",
         {"machine_id": {"type": "integer", "description": "Machine id"}}, get_machine_details),
    Tool("list_jobs",
         "Maintenance jobs ordered by priority, with schedule, technician, parts and the reason "
         "for their priority.",
         {"status": {"anyOf": [{"type": "string", "enum": ["proposed", "scheduled", "confirmed"]},
                               {"type": "null"}],
                     "description": "Filter by status; null for all. 'proposed' = not scheduled."}},
         list_jobs),
    Tool("get_technicians",
         "Technicians with skills, home base, upcoming absences and assigned jobs.",
         {}, get_technicians),
    Tool("check_parts",
         "Spare part stock, reservations for open jobs, open purchase orders and lead times. "
         "Without a SKU, lists parts below their reorder point and jobs waiting for parts.",
         {"sku": {"type": ["string", "null"],
                  "description": "SKU or part of it, e.g. 'AIR-FILTER-AC-S45'; null for all"}},
         check_parts),
    Tool("run_planner",
         "Re-plan the week (Mon-Sat) with the optimizer from the latest health assessments and "
         "current absences, blackouts and stock. Jobs whose slot and technician stay the same "
         "keep their id and customer message; changed ones get a new id and need a new message "
         "(jobs_needing_a_customer_message). Returns the schedule and KPIs vs. naive dispatching.",
         {}, run_planner, writes=True),
    Tool("plan_parts_orders",
         "Run spare parts planning: forecast demand (planned jobs, predicted failures, normal "
         "wear) against stock, open orders and lead times, and create purchase orders for every "
         "part below its reorder point. Call after the final re-plan.",
         {}, plan_parts_orders, writes=True),
    Tool("add_technician_absence",
         "Record that a technician is unavailable (sick, vacation, training). Re-plan afterwards.",
         {"technician_name": {"type": "string", "description": "Name or part of it"},
          "start_date": {"type": "string", "description": "First day, YYYY-MM-DD"},
          "end_date": {"type": "string", "description": "Last day (inclusive), YYYY-MM-DD"},
          "reason": {"type": "string"}},
         add_technician_absence, writes=True),
    Tool("add_customer_blackout",
         "Record a customer's request that no maintenance happens in a period, for the whole "
         "customer or one machine (e.g. when a customer rejects a slot). Re-plan afterwards.",
         {"customer_name": {"type": "string", "description": "Customer name or part of it"},
          "start_date": {"type": "string", "description": "First day, YYYY-MM-DD"},
          "end_date": {"type": "string", "description": "Last day (inclusive), YYYY-MM-DD"},
          "reason": {"type": "string"},
          "machine_id": {"type": ["integer", "null"],
                         "description": "Only this machine; null for the whole customer"}},
         add_customer_blackout, writes=True),
    Tool("propose_purchase_order",
         "Propose a spare part order. Created with status 'proposed'; a human approves it.",
         {"sku": {"type": "string", "description": "Exact SKU"},
          "quantity": {"type": "integer"},
          "reason": {"type": "string", "description": "Why, for the approver"}},
         propose_purchase_order, writes=True),
    Tool("draft_customer_notification",
         "Draft the notification asking the customer to accept or reschedule a scheduled job. "
         "Machine, part, urgency, duration and slot are filled in automatically; you write the "
         "short message. Saved as a draft; a human sends it.",
         {"job_id": {"type": "integer"},
          "message": {"type": "string",
                      "description": "2-4 polite sentences to the customer's maintenance manager"}},
         draft_customer_notification, writes=True),
    Tool("adjust_priority",
         "Change the priority of a machine's job by a factor between 0.5 and 2.0 when context "
         "the formula cannot see justifies it (diagnosis confidence, a customer's production "
         "situation, repeated faults, a weak or contradicting signal). 1.0 removes your "
         "adjustment. Applied at the next run_planner and shown to the dispatcher.",
         {"machine_id": {"type": "integer"},
          "factor": {"type": "number", "description": "0.5 to 2.0; 1.0 = remove adjustment"},
          "reason": {"type": "string", "description": "One sentence for the dispatcher"}},
         adjust_priority, writes=True),
]  # fmt: skip

DIAGNOSIS_TOOLS: list[Tool] = [
    Tool("get_sensor_history",
         "Daily sensor history of one machine: per signal the deviation from the machine's own "
         "normal value (corrected for load, room temperature and service phase) and the raw "
         "daily medians, plus running hours and fault stops.",
         {"machine_id": {"type": "integer"},
          "days": {"type": "integer", "description": "How many days back, 7 to 45 (21 is usual)"}},
         get_sensor_history),
    Tool("get_service_history",
         "Completed service jobs and earlier agent diagnoses of one machine.",
         {"machine_id": {"type": "integer"}}, get_service_history),
    Tool("save_diagnosis",
         "Store your diagnosis of one machine. It is shown on the machine page and passed to "
         "planning and to the customer (customer_summary only).",
         {"machine_id": {"type": "integer"},
          "failure_mode": {"type": "string", "enum": FAILURE_CODES,
                           "description": "Most likely developing fault, NONE or UNCLEAR"},
          "agrees_with_model": {"type": "boolean",
                                "description": "Agree with the ML model's failure mode?"},
          "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
          "summary": {"type": "string",
                      "description": "2-4 sentences for the technician: what is happening and why"},
          "evidence": {"type": "array", "items": {"type": "string"},
                       "description": "2-5 short facts from the data, with numbers"},
          "recommended_action": {"type": "string",
                                 "description": "What the technician should do or check on site"},
          "customer_summary": {"type": "string",
                               "description": "1-2 plain sentences for the customer, no internal "
                                              "costs or priorities"}},
         save_diagnosis, writes=True),
]  # fmt: skip

TOOLS_BY_NAME = {t.name: t for t in TOOLS}
READ_ONLY_TOOLS = [t for t in TOOLS if not t.writes]
