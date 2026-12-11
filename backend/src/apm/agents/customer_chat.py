"""Tools of the customer chat agent in the customer portal.

Every tool is scoped to ``ctx.customer_id``: the agent can only see that customer's
machines, visits and blocked periods, and its only write action is forwarding a request
to the dispatcher. Internal figures (priorities, costs, contract weights) are left out.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from apm.agents.tools import Tool, ToolContext, ToolError, latest_diagnosis
from apm.db.models import (
    Customer,
    DispatcherRequest,
    FailureMode,
    JobStatus,
    Machine,
    MachineStatus,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    Technician,
)
from apm.optimizer.problem import latest_assessments

VISIBLE_JOBS = (JobStatus.SCHEDULED, JobStatus.CONFIRMED)


def _customer(ctx: ToolContext) -> Customer:
    if ctx.customer_id is None:
        raise ToolError("No customer context")
    return ctx.session.get(Customer, ctx.customer_id)


def _machines(ctx: ToolContext) -> list[Machine]:
    c = _customer(ctx)
    return sorted((m for site in c.sites for m in site.machines), key=lambda m: m.id)


def _own(ctx: ToolContext, machine_id: int) -> Machine:
    m = ctx.session.get(Machine, machine_id)
    if m is None or m.site.customer_id != ctx.customer_id:
        raise ToolError(f"Machine {machine_id} is not one of your machines")
    return m


def _fmt(dt: datetime | None) -> str | None:
    return dt.strftime("%a %Y-%m-%d %H:%M") if dt else None


def _visit(s, j: MaintenanceJob) -> dict:
    fm = s.get(FailureMode, j.failure_mode_id) if j.failure_mode_id else None
    tech = s.get(Technician, j.technician_id) if j.technician_id else None
    return {"machine_id": j.machine_id, "work": fm.name if fm else "repair",
            "start": _fmt(j.scheduled_start), "end": _fmt(j.scheduled_end),
            "duration_h": j.estimated_duration_h, "technician": tech.name if tech else None,
            "status": "confirmed by you" if j.status == JobStatus.CONFIRMED
            else "proposed, waiting for your answer"}  # fmt: skip


def _state(m: Machine, ha, has_visit: bool) -> str:
    if m.status == MachineStatus.DOWN:
        return "stopped, repair " + ("scheduled" if has_visit else "being arranged")
    if has_visit:
        return "service planned"
    if ha and ha.p_failure_30d >= 0.5:
        return "needs attention"
    return "good"


def my_machines(ctx: ToolContext) -> dict:
    s = ctx.session
    assessments = latest_assessments(s)
    out = []
    for m in _machines(ctx):
        ha = assessments.get(m.id)
        visits = s.scalars(select(MaintenanceJob).where(
            MaintenanceJob.machine_id == m.id, MaintenanceJob.status.in_(VISIBLE_JOBS),
        )).all()  # fmt: skip
        d = latest_diagnosis(s, m.id)
        out.append({
            "machine_id": m.id, "model": m.model.name, "serial": m.serial,
            "site": f"{m.site.name}, {m.site.city}", "state": _state(m, ha, bool(visits)),
            "health_score": ha.health_score if ha else None,
            "condition_note": d.customer_summary if d else None,
            "next_visit": _visit(s, visits[0]) if visits else None,
        })  # fmt: skip
    return {"customer": _customer(ctx).name, "today": _fmt(ctx.now), "machines": out}


def my_machine(ctx: ToolContext, machine_id: int) -> dict:
    s = ctx.session
    m = _own(ctx, machine_id)
    ha = latest_assessments(s).get(m.id)
    fm = s.get(FailureMode, ha.failure_mode_id) if ha and ha.failure_mode_id else None
    d = latest_diagnosis(s, m.id)
    visits = s.scalars(select(MaintenanceJob).where(
        MaintenanceJob.machine_id == m.id, MaintenanceJob.status.in_(VISIBLE_JOBS),
        )).all()  # fmt: skip
    c = _customer(ctx)
    blocked = [
        {
            "start": str(b.start.date()),
            "last_day": str((b.end - timedelta(days=1)).date()),
            "reason": b.reason,
        }
        for b in c.blackout_windows
        if b.end > ctx.now and b.machine_id in (None, m.id) and b.site_id in (None, m.site_id)
    ]
    return {
        "machine_id": m.id, "model": m.model.name, "serial": m.serial,
        "site": f"{m.site.name}, {m.site.city}", "running_hours": round(m.running_hours),
        "usage_pattern": m.usage_schedule.pattern.replace("_", " "),
        "state": _state(m, ha, bool(visits)),
        "health_score": ha.health_score if ha else None,
        "chance_of_fault_within_30_days": None if ha is None else f"{ha.p_failure_30d:.0%}",
        "likely_issue": fm.name if fm and ha.p_failure_30d >= 0.3 else None,
        "diagnosis": None if d is None else {
            "summary": d.customer_summary, "planned_work": d.recommended_action},
        "visits": [_visit(s, j) for j in visits],
        "blocked_periods": blocked,
    }  # fmt: skip


def my_open_requests(ctx: ToolContext) -> dict:
    s = ctx.session
    sent = s.scalars(select(Notification).where(
        Notification.customer_id == ctx.customer_id,
        Notification.status == NotificationStatus.SENT)).all()  # fmt: skip
    forwarded = s.scalars(select(DispatcherRequest).where(
        DispatcherRequest.customer_id == ctx.customer_id, DispatcherRequest.status != "done")
        .order_by(DispatcherRequest.id.desc())).all()  # fmt: skip
    return {
        "maintenance_requests_awaiting_your_answer": [
            {"notification_id": n.id, "machine": n.payload.get("machine"),
             "work": n.payload.get("affected_part"), "slot": n.payload.get("slot"),
             "how_to_answer": "Accept or suggest another date under 'Maintenance requests'"}
            for n in sent
        ],
        "your_requests_with_the_service_team": [
            {"created": _fmt(r.created_at), "machine_id": r.machine_id, "request": r.text,
             "status": r.status.replace("_", " ")}
            for r in forwarded
        ],
    }  # fmt: skip


def forward_request_to_dispatcher(
    ctx: ToolContext, machine_id: int | None, request: str, preferred_dates: str | None
) -> dict:
    if machine_id is not None:
        _own(ctx, machine_id)
    if not request.strip():
        raise ToolError("Describe the request")
    r = DispatcherRequest(created_at=ctx.now, source="customer_chat", customer_id=ctx.customer_id,
                          machine_id=machine_id, text=request.strip(),
                          preferred_dates=(preferred_dates or "").strip() or None,
                          status="open", run_id=ctx.run_id)  # fmt: skip
    ctx.session.add(r)
    ctx.session.flush()
    return {
        "request_id": r.id,
        "status": "forwarded to the AeroComp service team",
        "next": "The dispatcher reviews it and confirms a new slot.",
    }


CUSTOMER_TOOLS: list[Tool] = [
    Tool("my_machines",
         "The customer's compressors with their state, condition note and next service visit.",
         {}, my_machines),
    Tool("my_machine",
         "Details of one of the customer's machines: condition, likely issue, diagnosis in plain "
         "words, planned visits and blocked periods.",
         {"machine_id": {"type": "integer"}}, my_machine),
    Tool("my_open_requests",
         "Maintenance requests waiting for the customer's answer, and requests the customer has "
         "already forwarded to the service team.",
         {}, my_open_requests),
    Tool("forward_request_to_dispatcher",
         "Forward a request to AeroComp's service dispatcher (e.g. move a visit, callback, "
         "report a problem). The dispatcher decides; nothing changes automatically.",
         {"machine_id": {"type": ["integer", "null"],
                         "description": "The machine concerned, or null"},
          "request": {"type": "string", "description": "Clear summary for the dispatcher"},
          "preferred_dates": {"type": ["string", "null"],
                              "description": "Dates the customer prefers or must avoid"}},
         forward_request_to_dispatcher, writes=True),
]  # fmt: skip
