"""Customer portal API: everything under /api/customer/{customer_id}/ is scoped to one customer.

Demo note: there is no authentication yet; the customer id in the URL selects the customer.
A real deployment needs login (e.g. OIDC) and must derive the customer from the session.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm import connected_care as cc
from apm.agents.tools import (
    ToolContext,
    ToolError,
    draft_customer_notification,
    latest_diagnosis,
)
from apm.catalog import applicable_failure_modes
from apm.db.models import (
    BlackoutWindow,
    Customer,
    FailureMode,
    JobStatus,
    JobType,
    Machine,
    MachineStatus,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    SimulationRun,
)
from apm.optimizer.problem import latest_assessments, production_intervals
from apm.optimizer.record import plan_week
from apm.seed import weekly_operating_hours
from apm.seed.fleet import USAGE_PATTERNS
from apm.simulator.machine import schedule_mask

ACTIVE_JOBS = [JobStatus.SCHEDULED, JobStatus.CONFIRMED, JobStatus.IN_PROGRESS]


class RescheduleIn(BaseModel):
    reason: str
    unavailable_from: date | None = None  # default: the proposed day
    unavailable_to: date | None = None


class ChatTurn(BaseModel):
    role: str  # user | assistant
    text: str


class ChatIn(BaseModel):
    messages: list[ChatTurn]


class BlackoutIn(BaseModel):
    start_date: date
    end_date: date
    reason: str
    machine_id: int | None = None


class UsageIn(BaseModel):
    pattern: str


def _midnight(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time())


def customer_router(
    db: Callable,
    now_of: Callable[[Session], datetime],
    telemetry_of,
    triggers=None,
    new_agent: Callable | None = None,
) -> APIRouter:
    """``triggers``: agent trigger queue (reschedules are handed to the agent when automatic
    runs are on). ``new_agent(session)``: creates an agent for the customer chat."""
    r = APIRouter(prefix="/api/customer")

    def get_customer(s: Session, cid: int) -> Customer:
        c = s.get(Customer, cid)
        if c is None:
            raise HTTPException(404, "Unknown customer")
        return c

    def own_machine(s: Session, c: Customer, mid: int) -> Machine:
        m = s.get(Machine, mid)
        if m is None or m.site.customer_id != c.id:
            raise HTTPException(404, "Machine not found for this customer")
        return m

    def machines_of(c: Customer) -> list[Machine]:
        return sorted((m for st in c.sites for m in st.machines), key=lambda m: m.id)

    # ------------------------------------------------------------------ directory (demo login)

    @r.get("")
    def directory(s: Session = Depends(db)) -> list[dict]:
        return [{"customer_id": c.id, "name": c.name, "industry": c.industry}
                for c in s.scalars(select(Customer).order_by(Customer.name))]  # fmt: skip

    # ------------------------------------------------------------------ overview

    @r.get("/{cid}")
    def overview(cid: int, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        now = now_of(s)
        assessments = latest_assessments(s)
        modes = {fm.id: fm.name for fm in s.scalars(select(FailureMode))}
        ms = machines_of(c)
        jobs = s.scalars(select(MaintenanceJob).where(
            MaintenanceJob.machine_id.in_([m.id for m in ms]),
            MaintenanceJob.status.in_(ACTIVE_JOBS))).all()  # fmt: skip
        next_visit = {}
        for j in sorted(jobs, key=lambda j: j.scheduled_start or now):
            next_visit.setdefault(j.machine_id, j)
        avail = _availability(s, ms, now, telemetry_of)
        rows = []
        for m in ms:
            ha = assessments.get(m.id)
            job = next_visit.get(m.id)
            if m.status == MachineStatus.DOWN:
                state, kind = (
                    "Stopped: repair " + ("scheduled" if job else "being arranged"),
                    "critical",
                )
            elif job:
                state, kind = "Service planned", "warning"
            elif ha and ha.p_failure_30d >= 0.5:
                state, kind = "Needs attention", "serious"
            else:
                state, kind = "Good", "good"
            issue = None
            if ha and ha.failure_mode_id and (ha.p_failure_30d >= 0.5 or job):
                issue = modes[ha.failure_mode_id]
            d = latest_diagnosis(s, m.id)
            note = d.customer_summary if d and kind != "good" else None
            rows.append({
                "machine_id": m.id, "model": m.model.name, "serial": m.serial,
                "site": m.site.city, "usage_pattern": m.usage_schedule.pattern,
                "health": ha.health_score if ha else None, "state": state, "state_kind": kind,
                "issue": issue, "agent_note": note,
                "availability_30d": avail["per_machine"].get(m.id),
                "next_visit": None if not job else {
                    "job_id": job.id, "start": job.scheduled_start.isoformat(),
                    "end": job.scheduled_end.isoformat(), "status": job.status.value},
            })  # fmt: skip
        awaiting = s.scalars(select(Notification).where(
            Notification.customer_id == c.id,
            Notification.status == NotificationStatus.SENT)).all()  # fmt: skip
        return {
            "customer": {
                "customer_id": c.id,
                "name": c.name,
                "industry": c.industry,
                "contract_tier": c.contract_tier.value,
                "sla_response_hours": c.sla_response_hours,
            },  # fmt: skip
            "now": now.isoformat(),
            "kpis": {
                "machines": len(ms),
                "availability_30d": avail["fleet"],
                "unplanned_downtime_h_30d": avail["fault_hours"],
                "planned_visits": len(jobs),
                "requests_awaiting_answer": len(awaiting),
                "machines_needing_attention": sum(x["state_kind"] != "good" for x in rows),
            },
            "machines": rows,
            "value": _customer_value(s, c, ms),
        }

    # ------------------------------------------------------------------ calendar

    @r.get("/{cid}/calendar")
    def calendar(cid: int, days: int = 14, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        now = now_of(s)
        end = now + timedelta(days=days)
        ms = machines_of(c)
        jobs = s.scalars(
            select(MaintenanceJob).where(
                MaintenanceJob.machine_id.in_([m.id for m in ms]),
                MaintenanceJob.status.in_(ACTIVE_JOBS + [JobStatus.DONE]),
                MaintenanceJob.scheduled_start >= now,
                MaintenanceJob.scheduled_start < end,
            )
        ).all()
        modes = {fm.id: fm.name for fm in s.scalars(select(FailureMode))}
        return {
            "start": now.isoformat(),
            "days": days,
            "machines": [
                {"machine_id": m.id, "name": f"#{m.id} {m.model.name}", "site": m.site.city,
                 "pattern": m.usage_schedule.pattern,
                 "operating": [[a, b] for a, b in
                               production_intervals(m.usage_schedule.weekly_hours, now, days)]}
                for m in ms
            ],  # minutes from start
            "blackouts": _blackouts(c, now, end),
            "visits": [
                {"job_id": j.id, "machine_id": j.machine_id, "start": j.scheduled_start.isoformat(),
                 "end": j.scheduled_end.isoformat(), "status": j.status.value,
                 "work": modes.get(j.failure_mode_id, "Repair after fault stop")}
                for j in jobs
            ],
        }  # fmt: skip

    # ------------------------------------------------------------------ notifications

    @r.get("/{cid}/notifications")
    def notifications(cid: int, s: Session = Depends(db)) -> list[dict]:
        c = get_customer(s, cid)
        rows = s.scalars(select(Notification).where(
            Notification.customer_id == c.id,
            Notification.status != NotificationStatus.PENDING,  # drafts are internal
        ).order_by(Notification.id.desc())).all()  # fmt: skip
        return [{"notification_id": n.id, "status": n.status.value, "job_id": n.job_id,
                 "sent_at": n.sent_at.isoformat() if n.sent_at else None,
                 "responded_at": n.responded_at.isoformat() if n.responded_at else None,
                 **{k: v for k, v in n.payload.items() if k != "actions"}}
                for n in rows]  # fmt: skip

    def pending_for(s: Session, c: Customer, nid: int) -> tuple[Notification, MaintenanceJob]:
        n = s.get(Notification, nid)
        if n is None or n.customer_id != c.id:
            raise HTTPException(404, "Notification not found")
        if n.status != NotificationStatus.SENT or n.job_id is None:
            raise HTTPException(409, f"This request is no longer open ({n.status.value})")
        job = s.get(MaintenanceJob, n.job_id)
        if job is None or job.status != JobStatus.SCHEDULED:
            raise HTTPException(409, "The proposed slot is no longer available")
        return n, job

    @r.post("/{cid}/notifications/{nid}/accept")
    def accept(cid: int, nid: int, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        n, job = pending_for(s, c, nid)
        n.status, n.responded_at = NotificationStatus.ACCEPTED, now_of(s)
        job.status = JobStatus.CONFIRMED
        return {"status": "accepted", "job_id": job.id, "slot": job.scheduled_start.isoformat()}

    @r.post("/{cid}/notifications/{nid}/reschedule")
    def reschedule(cid: int, nid: int, body: RescheduleIn, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        n, job = pending_for(s, c, nid)
        now = now_of(s)
        first = body.unavailable_from or job.scheduled_start.date()
        last = body.unavailable_to or first
        if last < first:
            raise HTTPException(400, "unavailable_to is before unavailable_from")
        machine = s.get(Machine, job.machine_id)
        # 1. Record the customer's constraint for this machine.
        s.add(BlackoutWindow(customer_id=c.id, site_id=machine.site_id, machine_id=machine.id,
                             start=_midnight(first), end=_midnight(last + timedelta(days=1)),
                             reason=f"Customer request: {body.reason}", strict=True))  # fmt: skip
        # 2. The answer closes this notification; it stays as history.
        n.status, n.responded_at = NotificationStatus.RESCHEDULE_REQUESTED, now
        n.requested_start = _midnight(last + timedelta(days=1))
        n.job_id = None
        s.flush()
        # 3. Re-plan the week around the new constraint.
        plan_week(s, now, 6, 5)
        # 4. Draft the new proposal for the dispatcher to check and send.
        new_job = s.scalars(select(MaintenanceJob).where(
            MaintenanceJob.machine_id == machine.id,
            MaintenanceJob.status == JobStatus.SCHEDULED)).first()  # fmt: skip
        span = f"{first:%d.%m.}{'' if last == first else f' to {last:%d.%m.}'}"
        if triggers is not None and triggers.enabled:
            # The coordinator reviews the new plan and writes the new proposal itself.
            s.commit()
            new = (
                f"The re-plan moved it to {new_job.scheduled_start:%a %d.%m. %H:%M} "
                f"(job {new_job.id})."
                if new_job
                else "The re-plan found no slot this week."
            )
            triggers.fire("customer_reschedule",
                          f"{c.name} declined the proposed slot for machine {machine.id} "
                          f"(reason: {body.reason}); they cannot have maintenance {span}. A strict "
                          f"blocked period was recorded and the week re-planned. {new} Review "
                          "the plan and priorities, then draft the customer notification for "
                          "the new slot, explaining the change.")  # fmt: skip
            return {"status": "reschedule_requested",
                    "new_slot": new_job.scheduled_start.isoformat() if new_job else None,
                    "message": "Thank you. Our planning agent is preparing a new proposal; you "
                               "will be notified once our service team has confirmed it.",
                    "agent_triggered": True}  # fmt: skip
        if new_job is None:
            return {
                "status": "reschedule_requested",
                "new_slot": None,
                "message": "No other slot this week; our service team will contact you.",
            }
        try:
            draft_customer_notification(
                ToolContext(session=s, now=now), new_job.id,
                f"Thank you for letting us know. We have moved the visit outside "
                f"{first:%d.%m.}{'' if last == first else f' to {last:%d.%m.}'} and propose "
                f"the slot below instead. Please accept it or suggest another time.")  # fmt: skip
        except ToolError:
            pass
        return {"status": "reschedule_requested", "new_slot": new_job.scheduled_start.isoformat(),
                "message": "A new slot has been proposed; you will be notified once our service "
                           "team has confirmed it."}  # fmt: skip

    # ------------------------------------------------------------------ chat

    @r.post("/{cid}/chat")
    def chat(cid: int, body: ChatIn, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        if new_agent is None:
            raise HTTPException(503, "The assistant is not available")
        history = [{"role": m.role, "text": m.text} for m in body.messages
                   if m.role in ("user", "assistant") and m.text.strip()]  # fmt: skip
        if not history or history[-1]["role"] != "user":
            raise HTTPException(400, "The last message must be from you")
        try:
            agent = new_agent(s)
            sub_model = agent.sub_agent().model
            agent.model, agent.effort, agent.trigger = sub_model, "low", "customer_portal"
            result = agent.customer_chat(c.id, history)
        except Exception as e:  # missing credentials, network, API errors
            msg = f"The assistant could not answer: {type(e).__name__}: {e}"
            raise HTTPException(502, msg) from e
        return {"reply": result.text, "run_id": result.run_id}

    # ------------------------------------------------------------------ settings

    @r.get("/{cid}/blackouts")
    def list_blackouts(cid: int, s: Session = Depends(db)) -> list[dict]:
        c = get_customer(s, cid)
        now = now_of(s)
        return _blackouts(c, now, now + timedelta(days=365))

    @r.post("/{cid}/blackouts")
    def add_blackout(cid: int, body: BlackoutIn, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        if body.end_date < body.start_date:
            raise HTTPException(400, "end_date is before start_date")
        site_id = None
        if body.machine_id is not None:
            site_id = own_machine(s, c, body.machine_id).site_id
        b = BlackoutWindow(
            customer_id=c.id,
            site_id=site_id,
            machine_id=body.machine_id,
            start=_midnight(body.start_date),
            end=_midnight(body.end_date + timedelta(days=1)),
            reason=body.reason,
        )
        s.add(b)
        s.flush()
        return {"blackout_id": b.id}

    @r.delete("/{cid}/blackouts/{bid}")
    def delete_blackout(cid: int, bid: int, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        b = s.get(BlackoutWindow, bid)
        if b is None or b.customer_id != c.id:
            raise HTTPException(404, "Blocked period not found")
        s.delete(b)
        return {"deleted": bid}

    @r.put("/{cid}/machines/{mid}/usage")
    def set_usage(cid: int, mid: int, body: UsageIn, s: Session = Depends(db)) -> dict:
        c = get_customer(s, cid)
        m = own_machine(s, c, mid)
        if body.pattern not in USAGE_PATTERNS:
            raise HTTPException(400, f"pattern must be one of {sorted(USAGE_PATTERNS)}")
        m.usage_schedule.pattern = body.pattern
        m.usage_schedule.weekly_hours = USAGE_PATTERNS[body.pattern]
        return {"machine_id": mid, "pattern": body.pattern}

    @r.get("/{cid}/usage-patterns")
    def usage_patterns(cid: int, s: Session = Depends(db)) -> dict:
        get_customer(s, cid)
        return USAGE_PATTERNS

    return r


def _blackouts(c: Customer, start: datetime, end: datetime) -> list[dict]:
    return [
        {"blackout_id": b.id, "start": b.start.isoformat(), "end": b.end.isoformat(),
         "reason": b.reason, "machine_id": b.machine_id,
         "site": b.site.city if b.site else None}
        for b in sorted(c.blackout_windows, key=lambda b: b.start)
        if b.end > start and b.start < end
    ]  # fmt: skip


def _customer_value(
    s: Session, c: Customer, machines: list[Machine], with_jobs: bool = True
) -> dict:
    """What Connected Care saves this customer: faults caught early so far and a yearly estimate."""
    from apm.optimizer.model import CRITICALITY_FACTOR

    repair_h: dict[int, float] = {}
    per_machine, totals = [], dict.fromkeys(
        ("operating_h", "downtime_h_without", "downtime_h_with",
         "lost_production_without", "lost_production_with"), 0.0)  # fmt: skip
    for m in machines:
        if m.model_id not in repair_h:
            modes = applicable_failure_modes(s, m.model)
            repair_h[m.model_id] = sum(fm.repair_duration_h for fm in modes) / max(len(modes), 1)
        v = cc.machine_value(
            weekly_hours=weekly_operating_hours(m.usage_schedule.weekly_hours),
            sla_response_h=c.sla_response_hours,
            mean_repair_h=repair_h[m.model_id],
            downtime_cost_per_h=c.downtime_cost_chf_per_h,
            criticality=m.criticality,
        )
        for k in totals:
            totals[k] += v[k]
        per_machine.append({
            "machine_id": m.id, "model": m.model.name,
            "saving_chf": round(v["lost_production_without"] - v["lost_production_with"]),
            "downtime_h_avoided": round(v["downtime_h_without"] - v["downtime_h_with"], 1),
        })  # fmt: skip
    fee = cc.CONNECTED_CARE_FEE * len(machines)
    saving = totals["lost_production_without"] - totals["lost_production_with"]
    op = totals["operating_h"] or 1.0

    # Faults found early by the analysis (predictive and Code Red jobs, not cancelled)
    by_id = {m.id: m for m in machines}
    jobs = [] if not with_jobs else s.scalars(select(MaintenanceJob).where(
        MaintenanceJob.machine_id.in_(list(by_id)),
        MaintenanceJob.job_type.in_([JobType.PREDICTIVE, JobType.EMERGENCY]),
        MaintenanceJob.failure_mode_id.is_not(None),
        MaintenanceJob.status != JobStatus.CANCELLED,
    ).order_by(MaintenanceJob.created_at)).all()  # fmt: skip
    caught = []
    for j in jobs:
        m, fm = by_id[j.machine_id], s.get(FailureMode, j.failure_mode_id)
        weekly_h = weekly_operating_hours(m.usage_schedule.weekly_hours)
        h = cc.downtime_per_breakdown_h(c.sla_response_hours, fm.repair_duration_h, weekly_h)
        caught.append({
            "job_id": j.id, "machine_id": m.id, "model": m.model.name, "fault": fm.name,
            "found_on": j.created_at.isoformat(), "status": j.status.value,
            "downtime_h_avoided": round(h, 1),
            "lost_production_avoided_chf": round(
                h * c.downtime_cost_chf_per_h * CRITICALITY_FACTOR[m.criticality], -1),
        })  # fmt: skip
    return {
        "fee_per_machine_chf": cc.CONNECTED_CARE_FEE,
        "fee_chf": fee,
        "downtime_cost_chf_per_h": c.downtime_cost_chf_per_h,
        "breakdowns_without": round(cc.BREAKDOWNS_PER_YEAR_WITHOUT * len(machines), 1),
        "breakdowns_with": round(cc.BREAKDOWNS_PER_YEAR_WITH * len(machines), 1),
        "downtime_h_without": round(totals["downtime_h_without"]),
        "downtime_h_with": round(totals["downtime_h_with"]),
        "availability_without": round(1 - totals["downtime_h_without"] / op, 4),
        "availability_with": round(1 - totals["downtime_h_with"] / op, 4),
        "lost_production_without_chf": round(totals["lost_production_without"], -2),
        "lost_production_with_chf": round(totals["lost_production_with"], -2),
        "saving_chf": round(saving, -2),
        "net_saving_chf": round(saving - fee, -2),
        "return_on_fee": round(saving / fee, 1) if fee else None,
        "per_machine": per_machine,
        "caught_early": caught,
    }


def fleet_value(s: Session) -> dict:
    """Connected Care value summed over all customers (for the internal dashboard)."""
    keys = ("fee_chf", "saving_chf", "downtime_h_without", "downtime_h_with",
            "lost_production_without_chf", "lost_production_with_chf")  # fmt: skip
    out = dict.fromkeys(keys, 0.0)
    for c in s.scalars(select(Customer)):
        ms = [m for st in c.sites for m in st.machines]
        v = _customer_value(s, c, ms, with_jobs=False)
        for k in keys:
            out[k] += v[k]
    out["return_on_fee"] = round(out["saving_chf"] / out["fee_chf"], 1) if out["fee_chf"] else None
    return out


def _availability(s: Session, machines: list[Machine], now: datetime, telemetry_of) -> dict:
    """Share of scheduled operating hours in the last 30 days without a fault stop."""
    run = s.scalars(select(SimulationRun).order_by(SimulationRun.id.desc())).first()
    empty = {"fleet": None, "fault_hours": None, "per_machine": {}}
    if run is None:
        return empty
    df = telemetry_of(run.telemetry_path)
    if "fault" not in df:
        return empty
    since = pd.Timestamp(now) - pd.Timedelta(days=30)
    per, sched_total, fault_total = {}, 0.0, 0.0
    for m in machines:
        t = df[(df.machine_id == m.id) & (df.ts >= since)]
        if t.empty:
            continue
        idx = pd.DatetimeIndex(t.ts)
        sched = schedule_mask(idx, m.usage_schedule.weekly_hours, m.usage_schedule.pattern)
        fault = t.fault.to_numpy().astype(bool) & sched
        if sched.sum():
            per[m.id] = round(1 - fault.sum() / sched.sum(), 4)
        sched_total += sched.sum()
        fault_total += fault.sum()
    step_h = run.freq_minutes / 60
    return {
        "fleet": round(1 - fault_total / sched_total, 4) if sched_total else None,
        "fault_hours": round(fault_total * step_h, 1),
        "per_machine": per,
    }
