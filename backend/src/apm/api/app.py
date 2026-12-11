"""REST API for the internal portal (and later the customer portal).

Run with ``apm serve``. If the frontend has been built (``web/dist``), it is served
from ``/`` as well, so the whole portal runs as one process.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from apm import connected_care as cc
from apm.agents.runner import MaintenanceAgent
from apm.agents.tools import (
    ToolContext,
    ToolError,
    get_machine_details,
    get_technicians,
    list_jobs,
)
from apm.agents.triggers import AgentTriggers
from apm.analysis.data import latest_run
from apm.analysis.telemetry import load_telemetry
from apm.api.customer import customer_router
from apm.api.customer import fleet_value as _fleet_value
from apm.db import create_all, get_engine, session_scope
from apm.db.models import (
    AgentRun,
    Customer,
    DispatcherRequest,
    ErpSync,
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
    PlanRun,
    PriorityAdjustment,
    PurchaseOrder,
    SimulationRun,
    Technician,
)
from apm.erp import ErpAdapter, consume_job_parts, get_erp, sync_erp
from apm.evaluation.kpis import BOARD_FILE
from apm.optimizer.problem import latest_assessments
from apm.optimizer.record import plan_week
from apm.parts import inventory_kpis, parts_report, plan_orders
from apm.seed.reference import SIGNALS

AT_RISK = 0.5
WEB_DIST = Path(__file__).resolve().parents[4] / "web" / "dist"


class TextIn(BaseModel):
    text: str


class ChatMessage(BaseModel):
    role: str  # user | assistant
    text: str


class ChatIn(BaseModel):
    messages: list[ChatMessage]


def create_app(
    engine: Engine | None = None,
    web_dist: Path | None = WEB_DIST,
    erp: ErpAdapter | None = None,
    agent_triggers: bool = False,
    agent_client_factory: Callable[[], Any] | None = None,
) -> FastAPI:
    """``agent_triggers``: start agent runs automatically on events (customer reschedule,
    parts delivery). ``agent_client_factory`` replaces the Claude client (tests)."""
    engine = engine or get_engine()
    erp = erp or get_erp()
    create_all(engine)  # adds tables introduced by newer versions; existing data untouched
    app = FastAPI(title="AeroComp Connected Care API", version="0.1.0")
    triggers = AgentTriggers(engine, agent_triggers, agent_client_factory)
    app.state.triggers = triggers

    def new_agent(s: Session, **kw) -> MaintenanceAgent:
        client = agent_client_factory() if agent_client_factory else None
        # checkpoint: never keep the database locked while waiting for Claude
        return MaintenanceAgent(ToolContext(session=s, now=_now(s), planner_time_limit_s=5),
                                client=client, checkpoint=True, **kw)  # fmt: skip

    def db() -> Iterator[Session]:
        with session_scope(engine) as s:
            yield s

    def ctx_for(s: Session) -> ToolContext:
        return ToolContext(session=s, now=_now(s), planner_time_limit_s=5)

    # ------------------------------------------------------------------ overview

    @app.get("/api/kpis")
    def kpis() -> dict:
        """Evaluation results behind the KPI board (written by `apm kpis`)."""
        if not BOARD_FILE.exists():
            raise HTTPException(404, "KPIs not measured yet: run `apm kpis`")
        return json.loads(BOARD_FILE.read_text(encoding="utf-8"))

    @app.get("/api/summary")
    def summary(s: Session = Depends(db)) -> dict:
        assessments = latest_assessments(s)
        machines = s.scalars(select(Machine)).all()
        down = [m for m in machines if m.status == MachineStatus.DOWN]
        at_risk = [m for m in machines
                   if m.status != MachineStatus.DOWN and m.id in assessments
                   and assessments[m.id].p_failure_30d >= AT_RISK]  # fmt: skip
        healthy = len(machines) - len(down) - len(at_risk)
        jobs = s.scalars(select(MaintenanceJob)).all()
        affected = {m.site.customer_id for m in down + at_risk}
        value_at_risk = sum(
            c.annual_contract_value_chf for c in s.scalars(select(Customer)) if c.id in affected
        )
        last_plan = s.scalars(select(PlanRun).order_by(PlanRun.id.desc())).first()
        bands = {"good (≥ 80)": 0, "watch (50-80)": 0, "poor (< 50)": 0}
        for ha in assessments.values():
            key = ("good (≥ 80)" if ha.health_score >= 80 else
                   "watch (50-80)" if ha.health_score >= 50 else "poor (< 50)")  # fmt: skip
            bands[key] += 1
        return {
            "now": _now(s).isoformat(),
            "machines": {"total": len(machines), "down": len(down), "at_risk": len(at_risk),
                         "healthy": healthy},  # fmt: skip
            "health_bands": bands,
            "avg_health": _r(sum(h.health_score for h in assessments.values())
                             / max(len(assessments), 1)),  # fmt: skip
            "jobs": {
                "scheduled": sum(j.status == JobStatus.SCHEDULED for j in jobs),
                "unscheduled": sum(j.status == JobStatus.PROPOSED for j in jobs),
                "confirmed": sum(j.status == JobStatus.CONFIRMED for j in jobs),
                "code_red": sum(j.is_code_red for j in jobs),
            },
            "contract_value_at_risk_chf": value_at_risk,
            "contracts": {
                "machines": len(machines),
                "annual_value_chf": sum(m.annual_fee_chf for m in machines),
                "fee_chf": cc.CONNECTED_CARE_FEE,
            },
            "customer_value": _fleet_value(s),
            "plan": None if last_plan is None else {
                "created_at": last_plan.created_at.isoformat(),
                "plan_start": last_plan.plan_start.isoformat(),
                **last_plan.kpis,
            },
            "inbox": {
                "notification_drafts": len(_pending_notifications(s)),
                "purchase_orders": len(_proposed_orders(s)),
            },
        }  # fmt: skip

    # ------------------------------------------------------------------ fleet

    @app.get("/api/machines")
    def machines(s: Session = Depends(db)) -> list[dict]:
        assessments = latest_assessments(s)
        modes = {fm.id: fm.name for fm in s.scalars(select(FailureMode))}
        out = []
        for m in s.scalars(select(Machine).order_by(Machine.id)):
            ha = assessments.get(m.id)
            c = m.site.customer
            out.append({
                "machine_id": m.id, "serial": m.serial, "model": m.model.name,
                "customer": c.name, "customer_id": c.id, "contract_tier": c.contract_tier.value,
                "city": m.site.city, "lat": m.site.lat, "lon": m.site.lon,
                "criticality": m.criticality, "status": m.status.value,
                "annual_fee_chf": m.annual_fee_chf,
                "usage_pattern": m.usage_schedule.pattern,
                "health": ha.health_score if ha else None,
                "p_fail_7d": _r(ha.p_failure_7d, 3) if ha else None,
                "p_fail_30d": _r(ha.p_failure_30d, 3) if ha else None,
                "likely_failure": modes.get(ha.failure_mode_id) if ha else None,
                "rul_days": _r(ha.rul_days) if ha else None,
                "explanation": ha.explanation if ha else None,
            })  # fmt: skip
        return out

    @app.get("/api/machines/{machine_id}")
    def machine(machine_id: int, s: Session = Depends(db)) -> dict:
        try:
            return get_machine_details(ctx_for(s), machine_id)
        except ToolError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/machines/{machine_id}/telemetry")
    def telemetry(machine_id: int, days: int = 21, s: Session = Depends(db)) -> dict:
        run = s.scalars(select(SimulationRun).order_by(SimulationRun.id.desc())).first()
        if run is None:
            raise HTTPException(404, "No telemetry yet. Run `apm simulate`.")
        df = _telemetry(run.telemetry_path)
        end = pd.Timestamp(run.reference_date)
        sel = df[(df.machine_id == machine_id) & (df.ts >= end - pd.Timedelta(days=days))]
        if sel.empty:
            raise HTTPException(404, f"No telemetry for machine {machine_id}")
        series = {}
        for sig in SIGNALS:
            if sig in sel and sel[sig].notna().any() and sig != "running_hours":
                series[sig] = [None if pd.isna(v) else round(float(v), 3) for v in sel[sig]]
        return {
            "machine_id": machine_id,
            "ts": [t.isoformat() for t in sel.ts],
            "running": sel.running.astype(int).tolist(),
            "signals": series,
            "labels": {k: SIGNALS[k] for k in series},
        }

    @app.get("/api/customers")
    def customers(s: Session = Depends(db)) -> list[dict]:
        assessments = latest_assessments(s)
        jobs = s.scalars(select(MaintenanceJob)).all()
        out = []
        for c in s.scalars(select(Customer).order_by(Customer.name)):
            ms = [m for site in c.sites for m in site.machines]
            hs = [assessments[m.id].health_score for m in ms if m.id in assessments]
            ids = {m.id for m in ms}
            out.append({
                "customer_id": c.id, "name": c.name, "industry": c.industry,
                "contract_tier": c.contract_tier.value,
                "annual_contract_value_chf": c.annual_contract_value_chf,
                "sla_response_hours": c.sla_response_hours,
                "downtime_cost_chf_per_h": c.downtime_cost_chf_per_h,
                "machines": len(ms),
                "machines_down": sum(m.status == MachineStatus.DOWN for m in ms),
                "machines_at_risk": sum(
                    1 for m in ms if m.id in assessments
                    and assessments[m.id].p_failure_30d >= AT_RISK
                    and m.status != MachineStatus.DOWN),
                "avg_health": _r(sum(hs) / len(hs)) if hs else None,
                "open_jobs": sum(j.machine_id in ids and j.status in (
                    JobStatus.PROPOSED, JobStatus.SCHEDULED, JobStatus.CONFIRMED) for j in jobs),
                "sites": [{"city": st.city, "lat": st.lat, "lon": st.lon} for st in c.sites],
            })  # fmt: skip
        return out

    # ------------------------------------------------------------------ jobs & schedule

    @app.get("/api/jobs")
    def jobs(status: str | None = None, s: Session = Depends(db)) -> list[dict]:
        if status and status not in {st.value for st in JobStatus}:
            raise HTTPException(400, f"Unknown status {status!r}")
        return list_jobs(ctx_for(s), status)["jobs"]

    @app.get("/api/technicians")
    def technicians(s: Session = Depends(db)) -> list[dict]:
        return get_technicians(ctx_for(s))["technicians"]

    @app.get("/api/schedule")
    def schedule(s: Session = Depends(db)) -> dict:
        now = _now(s)
        techs = s.scalars(select(Technician).order_by(Technician.id)).all()
        rows = []
        for t in techs:
            visits = []
            for j in s.scalars(select(MaintenanceJob)
                               .where(MaintenanceJob.technician_id == t.id)
                               .order_by(MaintenanceJob.scheduled_start)):  # fmt: skip
                m = s.get(Machine, j.machine_id)
                fm = s.get(FailureMode, j.failure_mode_id) if j.failure_mode_id else None
                visits.append({
                    "job_id": j.id, "machine_id": m.id, "customer": m.site.customer.name,
                    "city": m.site.city, "start": j.scheduled_start.isoformat(),
                    "end": j.scheduled_end.isoformat(), "type": j.job_type.value,
                    "status": j.status.value,
                    "failure_mode": fm.name if fm else "Corrective repair",
                    "code_red": j.is_code_red,
                    "needs_customer_approval": j.needs_customer_approval,
                })  # fmt: skip
            absences = [
                {"start": a.start.isoformat(), "end": a.end.isoformat(), "reason": a.reason}
                for a in t.absences
                if a.end > now and a.start < now + timedelta(days=7)
            ]
            rows.append({"technician_id": t.id, "name": t.name, "home_base": t.home_base_city,
                         "skills": t.skills, "visits": visits, "absences": absences})  # fmt: skip
        return {"plan_start": now.isoformat(), "days": 6, "technicians": rows}

    @app.post("/api/plan")
    def replan(s: Session = Depends(db)) -> dict:
        problem, plan, opt, naive = plan_week(s, _now(s), 6, 5)
        return {"jobs": len(problem.jobs), "scheduled": len(plan.visits),
                "total_cost_chf": round(opt.total_cost),
                "naive_total_cost_chf": round(naive.total_cost)}  # fmt: skip

    # ------------------------------------------------------------------ parts & inbox

    @app.get("/api/parts")
    def parts(s: Session = Depends(db)) -> dict:
        now = _now(s)
        rows = parts_report(s, now)
        weeks = [(now + timedelta(days=7 * w)).date().isoformat() for w in range(len(
            rows[0]["projected"]) if rows else 0)]  # fmt: skip
        return {"kpis": inventory_kpis(rows), "weeks": weeks, "parts": rows}

    @app.post("/api/parts/plan")
    def parts_plan(auto_approve_below_chf: float = 500.0, s: Session = Depends(db)) -> dict:
        orders = plan_orders(s, _now(s), auto_approve_below_chf, created_by="planner")
        return {"created": [_po_dict(s, po) for po in orders]}

    @app.get("/api/purchase-orders")
    def purchase_orders(s: Session = Depends(db)) -> list[dict]:
        rows = s.scalars(select(PurchaseOrder).order_by(PurchaseOrder.id.desc()).limit(100))
        return [_po_dict(s, po) for po in rows]

    @app.post("/api/sap/sync")
    def sap_sync(advance_days: int = 0, s: Session = Depends(db)) -> dict:
        """Sync with (mock) SAP. ``advance_days`` lets deliveries arrive in the demo."""
        # Look before the sync: it marks parts that arrive as available.
        waiting = s.scalars(
            select(JobPart)
            .join(MaintenanceJob, MaintenanceJob.id == JobPart.job_id)
            .where(JobPart.available.is_(False),
                   MaintenanceJob.status.not_in([JobStatus.DONE, JobStatus.CANCELLED]))
        ).all()  # fmt: skip
        result = sync_erp(s, erp, (_now(s) + timedelta(days=advance_days)).date())
        received = result.get("received") or []
        skus = {r["sku"] for r in received}
        supplied = [jp for jp in waiting if s.get(Part, jp.part_id).sku in skus]
        if supplied:
            items = ", ".join(f"{r['qty']}x {r['sku']}" for r in received)
            jobs = ", ".join(str(i) for i in sorted({jp.job_id for jp in supplied}))
            s.commit()  # the agent works in its own session
            result["agent_triggered"] = triggers.fire(
                "parts_delivery",
                f"SAP delivered: {items}. Jobs that were waiting for these parts: {jobs}. Check "
                "whether they can now be planned, re-plan if so, and draft notifications for "
                "newly scheduled jobs.")  # fmt: skip
        return result

    @app.get("/api/sap/status")
    def sap_status(s: Session = Depends(db)) -> dict:
        last = s.scalars(select(ErpSync).order_by(ErpSync.id.desc())).first()
        return {"system": erp.name,
                "last_sync": None if last is None else {
                    "at": last.created_at.isoformat(), **last.summary}}  # fmt: skip

    @app.get("/api/inbox")
    def inbox(s: Session = Depends(db)) -> dict:
        notes = []
        for n in _pending_notifications(s):
            c = s.get(Customer, n.customer_id)
            notes.append({"notification_id": n.id, "customer": c.name, "job_id": n.job_id,
                          "channel": n.channel, **n.payload})  # fmt: skip
        orders = []
        for po in _proposed_orders(s):
            p = s.get(Part, po.part_id)
            orders.append({
                "purchase_order_id": po.id, "sku": p.sku, "name": p.name,
                "quantity": po.quantity, "value_chf": round(po.quantity * p.unit_cost_chf, 2),
                "supplier": p.supplier, "reason": po.reason,
                "expected_delivery": str(po.expected_delivery) if po.expected_delivery else None,
            })  # fmt: skip
        approvals = [
            {"job_id": j.id, "machine_id": j.machine_id,
             "start": j.scheduled_start.isoformat() if j.scheduled_start else None,
             "reason": j.priority_reason}
            for j in s.scalars(select(MaintenanceJob)
                               .where(MaintenanceJob.needs_customer_approval.is_(True)))
        ]  # fmt: skip
        requests = [
            {"request_id": r.id, "created_at": r.created_at.isoformat(), "source": r.source,
             "customer": s.get(Customer, r.customer_id).name, "machine_id": r.machine_id,
             "text": r.text, "preferred_dates": r.preferred_dates, "status": r.status,
             "run_id": r.run_id}
            for r in s.scalars(select(DispatcherRequest)
                               .where(DispatcherRequest.status != "done")
                               .order_by(DispatcherRequest.id.desc()))
        ]  # fmt: skip
        return {"notifications": notes, "purchase_orders": orders,
                "blackout_exceptions": approvals, "requests": requests}  # fmt: skip

    @app.post("/api/requests/{rid}/{action}")
    def decide_request(rid: int, action: str, s: Session = Depends(db)) -> dict:
        r = s.get(DispatcherRequest, rid)
        if r is None or r.status == "done":
            raise HTTPException(404, "No open request with this id")
        if action == "done":
            r.status = "done"
        elif action == "agent":
            c = s.get(Customer, r.customer_id)
            r.status = "handed_to_agent"
            s.commit()
            triggers.fire("customer_request",
                          f"{c.name} asked via the customer portal"
                          f"{f' about machine {r.machine_id}' if r.machine_id else ''}: {r.text}"
                          f"{f' (dates: {r.preferred_dates})' if r.preferred_dates else ''}. "
                          "The dispatcher handed this request to you: handle it (e.g. record a "
                          "blocked period and re-plan, then draft a notification).",
                          force=True)  # fmt: skip
        else:
            raise HTTPException(400, "action must be done or agent")
        return {"request_id": rid, "status": r.status}

    @app.post("/api/notifications/{nid}/{action}")
    def decide_notification(nid: int, action: str, s: Session = Depends(db)) -> dict:
        n = s.get(Notification, nid)
        if n is None or n.status != NotificationStatus.PENDING:
            raise HTTPException(404, "No pending notification with this id")
        if action == "approve":
            n.status, n.sent_at = NotificationStatus.SENT, _now(s)  # demo: marked as sent
        elif action == "reject":
            n.status = NotificationStatus.EXPIRED
        else:
            raise HTTPException(400, "action must be approve or reject")
        return {"notification_id": nid, "status": n.status.value}

    @app.post("/api/purchase-orders/{po_id}/{action}")
    def decide_order(po_id: int, action: str, s: Session = Depends(db)) -> dict:
        po = s.get(PurchaseOrder, po_id)
        if po is None or po.status != OrderStatus.PROPOSED:
            raise HTTPException(404, "No proposed purchase order with this id")
        if action == "approve":
            po.status = OrderStatus.APPROVED
        elif action == "reject":
            po.status = OrderStatus.CANCELLED
        else:
            raise HTTPException(400, "action must be approve or reject")
        return {"purchase_order_id": po_id, "status": po.status.value}

    # ------------------------------------------------------------------ agent

    @app.get("/api/agent/runs")
    def agent_runs(limit: int = 40, s: Session = Depends(db)) -> list[dict]:
        runs = s.scalars(select(AgentRun).order_by(AgentRun.id.desc()).limit(limit)).all()
        return [_run_dict(r, actions=False) for r in runs]

    @app.post("/api/machines/{machine_id}/diagnose")
    def diagnose(machine_id: int, s: Session = Depends(db)) -> dict:
        if s.get(Machine, machine_id) is None:
            raise HTTPException(404, "Unknown machine")
        triggers.fire("manual", str(machine_id), kind="diagnosis", force=True)
        return {"queued": True, "machine_id": machine_id}

    @app.get("/api/agent/status")
    def agent_status(s: Session = Depends(db)) -> dict:
        running = s.scalars(select(AgentRun).where(AgentRun.finished_at.is_(None))).all()
        return {
            "triggers_enabled": triggers.enabled,
            "queued": triggers.pending,
            "running": [r.id for r in running],
            "last_error": triggers.last_error,
        }

    @app.get("/api/agent/runs/{run_id}")
    def agent_run(run_id: int, s: Session = Depends(db)) -> dict:
        r = s.get(AgentRun, run_id)
        if r is None:
            raise HTTPException(404, "Unknown run")
        return _run_dict(r, actions=True)

    @app.post("/api/agent/{kind}")
    def run_agent(kind: str, body: TextIn | None = None, s: Session = Depends(db)) -> dict:
        if kind not in ("weekly-plan", "event", "ask"):
            raise HTTPException(404, "Unknown agent task")
        if kind != "weekly-plan" and not (body and body.text.strip()):
            raise HTTPException(400, "text is required")
        if kind in ("weekly-plan", "event"):
            # Long multi-agent runs go to the background worker; the portal follows them in
            # the agent timeline.
            triggers.fire(
                "manual",
                body.text if body else "",
                kind="weekly_plan" if kind == "weekly-plan" else "event",
                force=True,
            )
            return {"queued": True, "kind": kind}
        try:
            result = new_agent(s).ask(body.text)
        except Exception as e:  # missing credentials, network, API errors
            hint = ""
            if "auth" in type(e).__name__.lower() or "api_key" in str(e).lower():
                hint = " Sign in with `ant auth login` (or set ANTHROPIC_API_KEY) and restart."
            raise HTTPException(502, f"Agent could not run: {type(e).__name__}: {e}.{hint}") from e
        return _run_dict(s.get(AgentRun, result.run_id), actions=True)

    @app.post("/api/jobs/{job_id}/{action}")
    def job_action(job_id: int, action: str, s: Session = Depends(db)) -> dict:
        j = s.get(MaintenanceJob, job_id)
        if j is None:
            raise HTTPException(404, "Unknown job")
        if action == "complete":
            if j.status not in (JobStatus.SCHEDULED, JobStatus.CONFIRMED, JobStatus.IN_PROGRESS):
                raise HTTPException(409, f"Job is {j.status.value}")
            j.status, j.completed_at = JobStatus.DONE, j.scheduled_end or _now(s)
            m = s.get(Machine, j.machine_id)
            m.status = MachineStatus.RUNNING
            for adj in s.scalars(
                select(PriorityAdjustment).where(
                    PriorityAdjustment.machine_id == m.id, PriorityAdjustment.active.is_(True)
                )
            ):
                adj.active = False  # job done: the adjustment has served  # fmt: skip
            used = consume_job_parts(s, j, erp)
            return {"job_id": job_id, "status": j.status.value, "parts_used": used}
        elif action == "cancel":
            if j.status in (JobStatus.DONE, JobStatus.CANCELLED):
                raise HTTPException(409, f"Job is {j.status.value}")
            j.status = JobStatus.CANCELLED
        else:
            raise HTTPException(400, "action must be complete or cancel")
        return {"job_id": job_id, "status": j.status.value}

    app.include_router(customer_router(db, _now, _telemetry, triggers, new_agent))

    # ------------------------------------------------------------------ frontend

    if web_dist is not None and (web_dist / "index.html").exists():
        app.mount("/assets", StaticFiles(directory=web_dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            f = web_dist / path
            return FileResponse(f if path and f.is_file() else web_dist / "index.html")

    else:

        @app.get("/", include_in_schema=False)
        def frontend_missing() -> HTMLResponse:
            return HTMLResponse(MISSING_FRONTEND_HTML.format(path=web_dist), status_code=503)

    return app


MISSING_FRONTEND_HTML = """<!doctype html><html><body style="font-family:sans-serif;max-width:640px;
margin:60px auto;line-height:1.5"><h1>The portal is not built yet</h1>
<p>The API is running (see <a href="/docs">/docs</a> or <a href="/api/summary">/api/summary</a>),
but the web frontend was not found at <code>{path}</code>.</p>
<p>Build it once (needs Node.js 22, or 20.19 or newer), then restart <code>apm serve</code>:</p>
<pre>cd web
npm install
npm run build</pre>
<p>For development with hot reload use <code>npm run dev</code> in <code>web/</code> instead
(http://localhost:5173).</p></body></html>"""


# --------------------------------------------------------------------------- helpers


def _r(v: float | None, digits: int = 1) -> float | None:
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(v, digits)


def _now(s: Session):
    try:
        return latest_run(s).reference_date
    except SystemExit as e:
        raise HTTPException(409, "No simulation run yet. Run `apm simulate`.") from e


def _telemetry(path: str) -> pd.DataFrame:
    return load_telemetry(path)


def _po_dict(s: Session, po: PurchaseOrder) -> dict:
    p = s.get(Part, po.part_id)
    return {"purchase_order_id": po.id, "sku": p.sku, "name": p.name, "quantity": po.quantity,
            "value_chf": round(po.quantity * p.unit_cost_chf, 2), "status": po.status.value,
            "created_by": po.created_by, "auto_approved": po.auto_approved,
            "sap_reference": po.sap_reference, "reason": po.reason,
            "created_at": po.created_at.isoformat(),
            "expected_delivery": str(po.expected_delivery) if po.expected_delivery else None,
            "delivered_at": str(po.delivered_at) if po.delivered_at else None}  # fmt: skip


def _pending_notifications(s: Session) -> list[Notification]:
    return s.scalars(
        select(Notification).where(Notification.status == NotificationStatus.PENDING)
    ).all()


def _proposed_orders(s: Session) -> list[PurchaseOrder]:
    q = select(PurchaseOrder).where(PurchaseOrder.status == OrderStatus.PROPOSED)
    return s.scalars(q).all()


def _run_dict(r: AgentRun, actions: bool) -> dict:
    d = {
        "run_id": r.id, "kind": r.kind, "model": r.model,
        "started_at": r.started_at.isoformat(),
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "stop_reason": r.stop_reason, "turns": r.turns, "input_tokens": r.input_tokens,
        "output_tokens": r.output_tokens, "final_text": r.final_text,
        "role": r.role, "trigger": r.trigger, "parent_id": r.parent_id,
        "running": r.finished_at is None, "task": r.task[:600],
        "tool_count": len(r.actions),
    }  # fmt: skip
    if actions:
        d["actions"] = [{"seq": a.seq, "tool": a.tool, "input": a.input,
                         "output": a.output[:2000], "is_error": a.is_error}
                        for a in r.actions]  # fmt: skip
    return d


def app_from_env() -> FastAPI:
    triggers = os.environ.get("APM_AGENT_TRIGGERS", "1").lower() not in ("0", "false", "off")
    return create_app(get_engine(os.environ.get("APM_DATABASE_URL")), agent_triggers=triggers)
