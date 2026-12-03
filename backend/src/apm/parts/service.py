"""Parts planning: forecast + reorder policy -> report and purchase order proposals."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.db.models import JobPart, MaintenanceJob, OrderStatus, Part, PurchaseOrder
from apm.parts.forecast import OPEN_JOBS, WEEKS, forecast_demand
from apm.parts.policy import Recommendation, recommend

OPEN_ORDERS = [OrderStatus.PROPOSED, OrderStatus.APPROVED, OrderStatus.ORDERED]
DEFAULT_AUTO_APPROVE_CHF = 500.0


def parts_report(session: Session, now: datetime) -> list[dict]:
    """One row per part: stock, open orders, forecast by source, policy figures."""
    forecasts = forecast_demand(session, now)
    arrivals: dict[int, list[float]] = defaultdict(lambda: [0.0] * WEEKS)
    on_order: dict[int, int] = defaultdict(int)
    for po in session.scalars(select(PurchaseOrder).where(PurchaseOrder.status.in_(OPEN_ORDERS))):
        on_order[po.part_id] += po.quantity
        days = (po.expected_delivery - now.date()).days if po.expected_delivery else 0
        arrivals[po.part_id][min(max(days // 7, 0), WEEKS - 1)] += po.quantity
    waiting: dict[int, int] = defaultdict(int)
    for jp in session.scalars(select(JobPart).join(MaintenanceJob).where(
            JobPart.available.is_(False), MaintenanceJob.status.in_(OPEN_JOBS))):  # fmt: skip
        waiting[jp.part_id] += 1

    rows = []
    for p in session.scalars(select(Part).order_by(Part.sku)):
        fc = forecasts[p.id]
        rec = recommend(fc, p.stock_qty, p.lead_time_days, p.safety_stock, on_order[p.id],
                        arrivals[p.id], now, waiting[p.id])  # fmt: skip
        rows.append({
            "part_id": p.id, "sku": p.sku, "name": p.name, "category": p.category,
            "unit": p.unit, "unit_cost_chf": p.unit_cost_chf, "supplier": p.supplier,
            "lead_time_days": p.lead_time_days,
            "stock_value_chf": round(p.stock_qty * p.unit_cost_chf, 2),
            "forecast": {"committed": [round(x, 2) for x in fc.committed],
                         "predicted": [round(x, 2) for x in fc.predicted],
                         "baseline": [round(x, 2) for x in fc.baseline]},
            "jobs_waiting": waiting[p.id],
            **{k: v for k, v in asdict(rec).items() if k not in ("part_id", "sku")},
            "order_by": rec.order_by.isoformat() if rec.order_by else None,
        })  # fmt: skip
    return rows


def plan_orders(
    session: Session,
    now: datetime,
    auto_approve_below_chf: float = DEFAULT_AUTO_APPROVE_CHF,
    created_by: str = "planner",
) -> list[PurchaseOrder]:
    """Create purchase orders for every part below its reorder point.

    Orders worth less than ``auto_approve_below_chf`` are approved right away (they go to SAP
    with the next sync); larger ones wait for a human in the approvals inbox. Open orders count
    towards the inventory position, so running this twice does not order twice.
    """
    created = []
    for row in parts_report(session, now):
        if row["order_qty"] <= 0:
            continue
        part = session.get(Part, row["part_id"])
        value = row["order_qty"] * part.unit_cost_chf
        auto = value < auto_approve_below_chf
        demand = sum(row["forecast"]["committed"][:2])
        reason = (
            f"Inventory position {row['inventory_position']} below reorder point "
            f"{row['reorder_point']:.1f} (lead time {part.lead_time_days} d, safety stock "
            f"{row['safety_stock']:.1f})."
            + (f" {demand:.0f} needed for planned jobs in the next 2 weeks." if demand else "")
            + (f" {row['jobs_waiting']} job(s) wait for this part." if row["jobs_waiting"] else "")
            + (f" Order by {row['order_by']}." if row["order_by"] else "")
        )  # fmt: skip
        po = PurchaseOrder(
            part_id=part.id, quantity=row["order_qty"],
            status=OrderStatus.APPROVED if auto else OrderStatus.PROPOSED,
            reason=reason, created_at=now, created_by=created_by, auto_approved=auto,
            expected_delivery=(now + timedelta(days=part.lead_time_days)).date(),
        )  # fmt: skip
        session.add(po)
        created.append(po)
    session.flush()
    return created


def inventory_kpis(rows: list[dict]) -> dict:
    return {
        "stock_value_chf": round(sum(r["stock_value_chf"] for r in rows), 2),
        "parts_below_reorder_point": sum(
            r["inventory_position"] < r["reorder_point"] for r in rows
        ),
        "parts_at_risk_of_stockout": sum(r["stockout_week"] is not None for r in rows),
        "jobs_waiting_for_parts": sum(r["jobs_waiting"] for r in rows),
        "on_order_value_chf": round(sum(r["on_order"] * r["unit_cost_chf"] for r in rows), 2),
    }


__all__ = ["Recommendation", "inventory_kpis", "parts_report", "plan_orders"]
