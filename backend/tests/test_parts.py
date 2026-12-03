from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apm.agents.tools import ToolContext, plan_parts_orders
from apm.api import create_app
from apm.db import session_scope
from apm.db.models import JobPart, JobStatus, MaintenanceJob, OrderStatus, Part, PurchaseOrder
from apm.erp import MockSapAdapter, consume_job_parts, sync_erp
from apm.optimizer.record import plan_week
from apm.parts import WEEKS, PartForecast, failure_rates, forecast_demand, parts_report, plan_orders
from apm.parts.policy import Z_95, recommend

NOW = datetime(2026, 12, 7)


@pytest.fixture
def session(pipeline_engine):
    with session_scope(pipeline_engine) as s:
        plan_week(s, NOW, 6, 2)
        yield s


def test_policy_math():
    fc = PartForecast(1, "X", "x")
    fc.committed[0] = 4
    fc.baseline = [1.0] * WEEKS
    # lead time 14 d: demand in lead time = weeks 0+1 = 5+1 = 6; with review week: 7
    rec = recommend(fc, stock=3, lead_time_days=14, min_safety_stock=1, on_order=0,
                    arrivals=[0.0] * WEEKS, now=NOW)  # fmt: skip
    ss = Z_95 * 7**0.5
    assert rec.safety_stock == pytest.approx(ss, abs=0.01)
    assert rec.reorder_point == pytest.approx(6 + ss, abs=0.01)
    assert rec.order_qty == round(7 + ss - 3 + 0.5)  # ceil(S - IP)
    assert rec.stockout_week == 0  # 3 in stock, 5 needed in week 0
    assert rec.order_by == NOW.date()

    rich = recommend(fc, stock=50, lead_time_days=14, min_safety_stock=1, on_order=0,
                     arrivals=[0.0] * WEEKS, now=NOW)  # fmt: skip
    assert rich.order_qty == 0 and rich.stockout_week is None


def test_failure_rates_from_history(session):
    rates = failure_rates(session, NOW)
    assert rates and all(r >= 0 for r in rates.values())
    # air filters clog far more often than airend bearings wear out
    assert rates["AIR_FILTER_CLOG"] > rates["BEARING_WEAR"]


def test_forecast_contains_committed_job_parts(session):
    fc = forecast_demand(session, NOW)
    job = session.scalars(select(MaintenanceJob).where(
        MaintenanceJob.status == JobStatus.SCHEDULED)).first()  # fmt: skip
    jp = session.scalars(select(JobPart).where(JobPart.job_id == job.id)).first()
    if jp is not None:
        assert fc[jp.part_id].committed[0] >= jp.quantity
    assert any(sum(f.baseline[4:]) > 0 for f in fc.values())
    assert all(sum(f.baseline[:4]) == 0 for f in fc.values())  # baseline only after 4 weeks


def test_plan_orders_is_idempotent_and_respects_approval_limit(session):
    for p in session.scalars(select(Part)):
        p.stock_qty = 0  # force orders
    session.flush()
    first = plan_orders(session, NOW, auto_approve_below_chf=0)
    assert first and all(po.status == OrderStatus.PROPOSED for po in first)
    assert plan_orders(session, NOW) == []  # open orders count as inventory
    for po in first:
        session.delete(po)
    session.flush()
    auto = plan_orders(session, NOW, auto_approve_below_chf=1e9)
    assert auto and all(po.status == OrderStatus.APPROVED and po.auto_approved for po in auto)
    assert all(po.expected_delivery > NOW.date() for po in auto)


def test_sap_sync_orders_deliveries_and_goods_issue(session, tmp_path):
    erp = MockSapAdapter(tmp_path / "sap.json")
    part = session.scalars(select(Part).where(Part.sku == "AIR-FILTER-AC-S45")).one()
    start = part.stock_qty
    po = PurchaseOrder(part_id=part.id, quantity=5, status=OrderStatus.APPROVED, reason="t",
                       created_at=NOW, expected_delivery=date(2026, 12, 10))  # fmt: skip
    session.add(po)
    session.flush()

    s1 = sync_erp(session, erp, NOW.date())
    assert po.status == OrderStatus.ORDERED and po.sap_reference.startswith("PR")
    assert s1["pushed"][0]["sap"] == po.sap_reference and s1["received"] == []

    s2 = sync_erp(session, erp, NOW.date() + timedelta(days=5))
    assert po.status == OrderStatus.DELIVERED and po.delivered_at == date(2026, 12, 10)
    assert s2["received"][0]["qty"] == 5
    assert part.stock_qty == start + 5 == erp.get_stock()["AIR-FILTER-AC-S45"]

    reserved = select(JobPart.job_id).where(JobPart.part_id == part.id)
    job = session.scalars(select(MaintenanceJob).where(MaintenanceJob.id.not_in(reserved))).first()
    session.add(JobPart(job_id=job.id, part_id=part.id, quantity=2))
    session.flush()
    consume_job_parts(session, job, erp)
    assert part.stock_qty == start + 3 == erp.get_stock()["AIR-FILTER-AC-S45"]


def test_parts_report_shape(session):
    rows = parts_report(session, NOW)
    assert len(rows) == 33
    r = rows[0]
    assert len(r["projected"]) == WEEKS and set(r["forecast"]) == {"committed", "predicted",
                                                                    "baseline"}  # fmt: skip
    assert r["reorder_point"] >= r["safety_stock"] > 0


def test_agent_tool_plans_orders(session):
    for p in session.scalars(select(Part)):
        p.stock_qty = 0
    out = plan_parts_orders(ToolContext(session=session, now=NOW))
    assert out["created"]
    assert {o["status"] for o in out["created"]} <= {"proposed", "approved"}
    assert session.scalars(select(PurchaseOrder)).first().created_by == "agent"


def test_parts_api(pipeline_engine, tmp_path):
    client = TestClient(create_app(pipeline_engine, web_dist=None,
                                   erp=MockSapAdapter(tmp_path / "sap.json")))  # fmt: skip
    client.post("/api/plan")
    data = client.get("/api/parts").json()
    assert len(data["parts"]) == 33 and len(data["weeks"]) == WEEKS
    assert {"stock_value_chf", "parts_below_reorder_point"} <= set(data["kpis"])
    created = client.post("/api/parts/plan?auto_approve_below_chf=1000000").json()["created"]
    sync = client.post("/api/sap/sync?advance_days=30").json()
    assert len(sync["pushed"]) == len(created)
    assert len(sync["received"]) == len(created)  # all lead times are below 30 days
    assert client.get("/api/sap/status").json()["last_sync"]["stock_updates"] >= 0
    orders = client.get("/api/purchase-orders").json()
    assert all(o["status"] == "delivered" for o in orders)

    job = client.get("/api/jobs?status=scheduled").json()[0]
    done = client.post(f"/api/jobs/{job['job_id']}/complete").json()
    assert done["status"] == "done" and len(done["parts_used"]) == len(job["parts"])
