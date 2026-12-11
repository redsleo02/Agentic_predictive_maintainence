from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from apm.api import create_app
from apm.db import session_scope
from apm.db.models import (
    MaintenanceJob,
    Notification,
    NotificationStatus,
    OrderStatus,
    Part,
    PurchaseOrder,
)
from apm.erp import MockSapAdapter


@pytest.fixture
def client(pipeline_engine, tmp_path):
    return TestClient(
        create_app(pipeline_engine, web_dist=None, erp=MockSapAdapter(tmp_path / "sap.json"))
    )


def test_summary_and_fleet(client):
    s = client.get("/api/summary").json()
    m = s["machines"]
    assert m["total"] == 50 and m["down"] + m["at_risk"] + m["healthy"] == 50
    assert sum(s["health_bands"].values()) == 50
    assert s["plan"] is None  # nothing planned yet

    machines = client.get("/api/machines").json()
    assert len(machines) == 50
    assert {"health", "p_fail_30d", "lat", "lon", "customer"} <= set(machines[0])

    detail = client.get(f"/api/machines/{machines[0]['machine_id']}").json()
    assert detail["customer"]["name"] == machines[0]["customer"]
    assert client.get("/api/machines/9999").status_code == 404

    customers = client.get("/api/customers").json()
    assert len(customers) == 10
    assert sum(c["machines"] for c in customers) == 50


def test_telemetry(client):
    t = client.get("/api/machines/1/telemetry?days=7").json()
    assert len(t["ts"]) == 7 * 24
    assert "discharge_temp_c" in t["signals"]
    assert all(len(v) == len(t["ts"]) for v in t["signals"].values())


def test_plan_schedule_and_jobs(client):
    r = client.post("/api/plan").json()
    assert r["jobs"] >= r["scheduled"] >= 0
    summary = client.get("/api/summary").json()
    assert summary["plan"]["optimized"]["jobs_total"] == r["jobs"]
    assert summary["plan"]["naive"]["total_cost"] >= 0

    jobs = client.get("/api/jobs").json()
    assert len(jobs) == r["jobs"]
    priorities = [j["priority_chf"] for j in jobs]
    assert priorities == sorted(priorities, reverse=True)
    assert client.get("/api/jobs?status=bogus").status_code == 400

    sched = client.get("/api/schedule").json()
    assert len(sched["technicians"]) == 4
    visits = [v for t in sched["technicians"] for v in t["visits"]]
    assert len(visits) == r["scheduled"]


def test_inbox_approvals(client, pipeline_engine):
    client.post("/api/plan")
    with session_scope(pipeline_engine) as s:
        part = s.query(Part).first()
        s.add(
            PurchaseOrder(
                part_id=part.id,
                quantity=3,
                status=OrderStatus.PROPOSED,
                reason="test",
                created_at=datetime(2026, 12, 7),
            )
        )
        job = s.query(MaintenanceJob).first()
        s.add(
            Notification(
                customer_id=1,
                job_id=job.id,
                channel="email",
                status=NotificationStatus.PENDING,
                payload={"message": "hi"},
            )
        )

    inbox = client.get("/api/inbox").json()
    assert len(inbox["notifications"]) == 1 and len(inbox["purchase_orders"]) == 1
    nid = inbox["notifications"][0]["notification_id"]
    pid = inbox["purchase_orders"][0]["purchase_order_id"]

    assert client.post(f"/api/notifications/{nid}/approve").json()["status"] == "sent"
    assert client.post(f"/api/notifications/{nid}/approve").status_code == 404  # already done
    assert client.post(f"/api/purchase-orders/{pid}/reject").json()["status"] == "cancelled"
    assert client.post(f"/api/purchase-orders/{pid}/maybe").status_code == 404
    inbox = client.get("/api/inbox").json()
    assert inbox["notifications"] == [] and inbox["purchase_orders"] == []


def test_agent_endpoint_validation(client):
    assert client.post("/api/agent/dance").status_code == 404
    assert client.post("/api/agent/ask", json={"text": " "}).status_code == 400
    assert client.get("/api/agent/runs").json() == []


def test_root_explains_missing_frontend(pipeline_engine, tmp_path):
    client = TestClient(create_app(pipeline_engine, web_dist=tmp_path / "no-dist",
                                   erp=MockSapAdapter(tmp_path / "sap.json")))  # fmt: skip
    r = client.get("/")
    assert r.status_code == 503 and "npm run build" in r.text


def test_kpi_board(client):
    board = client.get("/api/kpis").json()
    kpis = {k["key"]: k for k in board["kpis"]}
    assert set(kpis) == {
        "availability", "breakdowns", "lost_production", "service_cost",
        "plan_cost", "warning_time", "false_alarms",
    }  # fmt: skip
    for k in kpis.values():
        assert len(k["trend"]) == len(k["dates"]) > 1
    assert kpis["breakdowns"]["value"] < kpis["breakdowns"]["today"]
