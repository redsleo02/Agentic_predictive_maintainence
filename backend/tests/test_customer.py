from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apm.agents.tools import ToolContext, ToolError, draft_customer_notification, run_planner
from apm.api import create_app
from apm.db import session_scope
from apm.db.models import (
    BlackoutWindow,
    JobStatus,
    Machine,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    TechnicianAbsence,
)
from apm.erp import MockSapAdapter
from apm.optimizer import PlanningJob, naive_plan, solve
from tests.test_optimizer import MONDAY, job, problem, tech

NOW = datetime(2026, 12, 7)


@pytest.fixture
def env(pipeline_engine, tmp_path):
    client = TestClient(
        create_app(pipeline_engine, web_dist=None, erp=MockSapAdapter(tmp_path / "sap.json"))
    )
    client.post("/api/plan")
    return client, pipeline_engine


def scheduled_jobs(engine) -> list[tuple[int, int, int]]:
    """(job_id, machine_id, customer_id) of scheduled jobs."""
    with session_scope(engine) as s:
        rows = s.scalars(
            select(MaintenanceJob).where(MaintenanceJob.status == JobStatus.SCHEDULED)
        ).all()
        return [(j.id, j.machine_id, s.get(Machine, j.machine_id).site.customer_id) for j in rows]


def send_proposal(client, engine, job_id: int) -> int:
    """Draft (as the agent would) and approve (as the dispatcher would) a notification."""
    with session_scope(engine) as s:
        draft_customer_notification(ToolContext(session=s, now=NOW), job_id, "Please confirm.")
    nid = client.get("/api/inbox").json()["notifications"][-1]["notification_id"]
    assert client.post(f"/api/notifications/{nid}/approve").json()["status"] == "sent"
    return nid


def test_directory_and_overview(env):
    client, _ = env
    customers = client.get("/api/customer").json()
    assert len(customers) == 10
    cid = customers[0]["customer_id"]
    o = client.get(f"/api/customer/{cid}").json()
    assert o["kpis"]["machines"] == len(o["machines"]) > 0
    a = o["kpis"]["availability_30d"]
    assert a is None or 0 <= a <= 1
    assert {"state", "state_kind", "next_visit", "health"} <= set(o["machines"][0])
    assert "priority" not in str(o)  # internal economics stay internal
    assert client.get("/api/customer/999").status_code == 404


def test_savings_estimate(env):
    from apm.connected_care import CONNECTED_CARE_FEE

    client, engine = env
    total_saving = 0.0
    for c in client.get("/api/customer").json():
        o = client.get(f"/api/customer/{c['customer_id']}").json()
        v = o["value"]
        n = len(o["machines"])
        assert v["fee_chf"] == n * CONNECTED_CARE_FEE
        assert v["downtime_h_with"] < v["downtime_h_without"]
        assert v["availability_without"] < v["availability_with"] <= 1
        assert v["lost_production_with_chf"] < v["lost_production_without_chf"]
        assert v["saving_chf"] > v["fee_chf"]  # Connected Care pays off for every customer
        assert len(v["per_machine"]) == n
        for caught in v["caught_early"]:
            assert caught["downtime_h_avoided"] > 0
        total_saving += v["saving_chf"]
    fleet = client.get("/api/summary").json()["customer_value"]
    assert abs(fleet["saving_chf"] - total_saving) < 1_000
    assert fleet["return_on_fee"] > 1


def test_accept_confirms_and_replan_keeps_the_appointment(env):
    client, engine = env
    job_id, machine_id, cid = scheduled_jobs(engine)[0]
    nid = send_proposal(client, engine, job_id)

    inbox = client.get(f"/api/customer/{cid}/notifications").json()
    assert [n["notification_id"] for n in inbox] == [nid] and inbox[0]["status"] == "sent"
    assert client.get(f"/api/customer/{cid}").json()["kpis"]["requests_awaiting_answer"] == 1

    r = client.post(f"/api/customer/{cid}/notifications/{nid}/accept").json()
    assert r["status"] == "accepted"
    assert client.post(f"/api/customer/{cid}/notifications/{nid}/accept").status_code == 409

    client.post("/api/plan")  # re-plan must keep the confirmed job, not duplicate it
    with session_scope(engine) as s:
        jobs = s.scalars(
            select(MaintenanceJob).where(MaintenanceJob.machine_id == machine_id)
        ).all()
        assert [j.status for j in jobs] == [JobStatus.CONFIRMED]
        assert jobs[0].id == job_id

    cal = client.get(f"/api/customer/{cid}/calendar").json()
    assert any(v["job_id"] == job_id and v["status"] == "confirmed" for v in cal["visits"])

    assert client.post(f"/api/jobs/{job_id}/complete").json()["status"] == "done"
    assert any(j["job_id"] == job_id for j in client.get("/api/jobs?status=done").json())


def test_reschedule_blocks_the_day_and_proposes_a_new_slot(env):
    client, engine = env
    job_id, machine_id, cid = scheduled_jobs(engine)[0]
    with session_scope(engine) as s:
        old_day = s.get(MaintenanceJob, job_id).scheduled_start.date()
    nid = send_proposal(client, engine, job_id)

    r = client.post(f"/api/customer/{cid}/notifications/{nid}/reschedule",
                    json={"reason": "big order that day"}).json()  # fmt: skip
    assert r["status"] == "reschedule_requested"

    with session_scope(engine) as s:
        n = s.get(Notification, nid)
        assert n.status == NotificationStatus.RESCHEDULE_REQUESTED and n.job_id is None
        b = s.scalars(select(BlackoutWindow).where(BlackoutWindow.machine_id == machine_id)).one()
        assert b.start.date() == old_day
        new = s.scalars(
            select(MaintenanceJob).where(
                MaintenanceJob.machine_id == machine_id,
                MaintenanceJob.status.in_([JobStatus.SCHEDULED, JobStatus.PROPOSED]),
            )
        ).one()
        if new.scheduled_start is not None:
            assert new.scheduled_start.date() != old_day
            assert r["new_slot"] is not None
            # a new draft waits for the dispatcher
            drafts = client.get("/api/inbox").json()["notifications"]
            assert any(d["job_id"] == new.id for d in drafts)


def test_replan_without_changes_keeps_sent_notifications_valid(env):
    client, engine = env
    job_id, _, cid = scheduled_jobs(engine)[0]
    nid = send_proposal(client, engine, job_id)
    client.post("/api/plan")
    with session_scope(engine) as s:
        n = s.get(Notification, nid)
        if s.get(MaintenanceJob, job_id) is not None:  # same slot found again
            assert n.status == NotificationStatus.SENT and n.job_id == job_id
        else:  # slot changed: the customer sees it as superseded
            assert n.status == NotificationStatus.EXPIRED and n.job_id is None


def test_customer_scoping(env):
    client, engine = env
    job_id, machine_id, cid = scheduled_jobs(engine)[0]
    nid = send_proposal(client, engine, job_id)
    other = next(c["customer_id"] for c in client.get("/api/customer").json()
                 if c["customer_id"] != cid)  # fmt: skip
    assert client.post(f"/api/customer/{other}/notifications/{nid}/accept").status_code == 404
    assert client.get(f"/api/customer/{other}/notifications").json() == []
    r = client.put(
        f"/api/customer/{other}/machines/{machine_id}/usage", json={"pattern": "one_shift"}
    )
    assert r.status_code == 404


def test_blackouts_and_usage(env):
    client, _ = env
    cid = client.get("/api/customer").json()[0]["customer_id"]
    mid = client.get(f"/api/customer/{cid}").json()["machines"][0]["machine_id"]
    before = len(client.get(f"/api/customer/{cid}/blackouts").json())
    bid = client.post(f"/api/customer/{cid}/blackouts", json={
        "start_date": "2026-12-14", "end_date": "2026-12-16", "reason": "inventory",
        "machine_id": mid}).json()["blackout_id"]  # fmt: skip
    listed = client.get(f"/api/customer/{cid}/blackouts").json()
    assert len(listed) == before + 1 and any(b["blackout_id"] == bid for b in listed)
    assert (
        client.post(
            f"/api/customer/{cid}/blackouts",
            json={"start_date": "2026-12-16", "end_date": "2026-12-14", "reason": "x"},
        ).status_code
        == 400
    )
    assert client.delete(f"/api/customer/{cid}/blackouts/{bid}").status_code == 200

    assert client.put(f"/api/customer/{cid}/machines/{mid}/usage",
                      json={"pattern": "continuous"}).status_code == 200  # fmt: skip
    m = next(
        x for x in client.get(f"/api/customer/{cid}").json()["machines"] if x["machine_id"] == mid
    )
    assert m["usage_pattern"] == "continuous"
    assert client.put(f"/api/customer/{cid}/machines/{mid}/usage",
                      json={"pattern": "whenever"}).status_code == 400  # fmt: skip


def test_solver_keeps_confirmed_appointments_fixed():
    fixed: PlanningJob = job("FIXED", fixed_tech_id=1, fixed_start=2 * 1440 + 10 * 60,
                             priority_chf=1.0, waiting_cost_per_min=0.0)  # fmt: skip
    p = problem([fixed, job("NEW", waiting_cost_per_min=1.0)], [tech()])
    plan = solve(p, 1)
    v = next(x for x in plan.visits if x.job_key == "FIXED")
    assert (v.tech_id, v.start) == (1, 2 * 1440 + 10 * 60)
    nv = next(x for x in naive_plan(p).visits if x.job_key == "FIXED")
    assert nv.start == 2 * 1440 + 10 * 60
    assert MONDAY.weekday() == 0


def test_confirmed_visit_moves_when_the_technician_is_absent(env):
    client, engine = env
    job_id, machine_id, cid = scheduled_jobs(engine)[0]
    nid = send_proposal(client, engine, job_id)
    client.post(f"/api/customer/{cid}/notifications/{nid}/accept")
    with session_scope(engine) as s:
        j = s.get(MaintenanceJob, job_id)
        sick, day = j.technician_id, j.scheduled_start.replace(hour=0, minute=0)
        s.add(TechnicianAbsence(technician_id=sick, start=day, end=day + timedelta(days=1),
                                reason="sick"))  # fmt: skip
    client.post("/api/plan")
    with session_scope(engine) as s:
        (j,) = s.scalars(
            select(MaintenanceJob).where(MaintenanceJob.machine_id == machine_id)
        ).all()
        assert j.status != JobStatus.CONFIRMED
        same_day = j.scheduled_start is not None and j.scheduled_start.date() == day.date()
        assert not (j.technician_id == sick and same_day)
        assert s.get(Notification, nid).status == NotificationStatus.EXPIRED


def test_one_customer_message_per_job(env):
    client, engine = env
    job_id, _, _ = scheduled_jobs(engine)[0]
    with session_scope(engine) as s:
        ctx = ToolContext(session=s, now=NOW)
        draft_customer_notification(ctx, job_id, "First text.")
        draft_customer_notification(ctx, job_id, "Better text.")
        (n,) = s.scalars(select(Notification).where(Notification.job_id == job_id)).all()
        assert n.payload["message"] == "Better text."
        n.status = NotificationStatus.SENT
        s.flush()
        with pytest.raises(ToolError, match="already has"):
            draft_customer_notification(ctx, job_id, "Again.")
        assert job_id not in run_planner(ctx)["jobs_needing_a_customer_message"]
