"""Synchronise the planning database with the ERP.

1. Push: approved purchase orders become purchase requisitions in SAP (status *ordered*).
2. Receive: deliveries due by ``today`` are booked; their orders become *delivered*.
3. Pull: stock levels are copied from SAP, which masters the inventory.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.db.models import ErpSync, JobPart, MaintenanceJob, OrderStatus, Part, PurchaseOrder
from apm.erp.base import ErpAdapter


def sync_erp(session: Session, erp: ErpAdapter, today: date) -> dict:
    parts = {p.sku: p for p in session.scalars(select(Part))}
    erp.ensure_materials({sku: p.stock_qty for sku, p in parts.items()})

    pushed = []
    for po in session.scalars(select(PurchaseOrder).where(
            PurchaseOrder.status == OrderStatus.APPROVED,
            PurchaseOrder.sap_reference.is_(None))):  # fmt: skip
        part = session.get(Part, po.part_id)
        note = f"APM order {po.id}: {po.reason or ''}"[:200]
        ref = erp.create_purchase_requisition(part.sku, po.quantity,
                                              po.expected_delivery or today, note)  # fmt: skip
        po.sap_reference, po.status = ref, OrderStatus.ORDERED
        pushed.append({"order": po.id, "sap": ref, "sku": part.sku, "qty": po.quantity})

    received = []
    for d in erp.receive_deliveries(today):
        po = session.scalars(select(PurchaseOrder).where(
            PurchaseOrder.sap_reference == d.reference)).first()  # fmt: skip
        if po is not None:
            po.status, po.delivered_at = OrderStatus.DELIVERED, d.delivered_on
        received.append({"sap": d.reference, "sku": d.sku, "qty": d.quantity})

    changed = 0
    for sku, qty in erp.get_stock().items():
        if sku in parts and parts[sku].stock_qty != qty:
            parts[sku].stock_qty = qty
            changed += 1

    # Parts that were missing for a job may be available now.
    for jp in session.scalars(select(JobPart).where(JobPart.available.is_(False))):
        part = session.get(Part, jp.part_id)
        if part.stock_qty >= jp.quantity:
            jp.available = True

    summary = {"today": today.isoformat(), "pushed": pushed, "received": received,
               "stock_updates": changed}  # fmt: skip
    session.add(ErpSync(created_at=datetime.now(UTC).replace(tzinfo=None), system=erp.name,
                        summary=summary))  # fmt: skip
    session.flush()
    return summary


def consume_job_parts(session: Session, job: MaintenanceJob, erp: ErpAdapter | None) -> list[dict]:
    """Book the parts used by a completed job (goods issue) and reduce local stock."""
    used = []
    for jp in session.scalars(select(JobPart).where(JobPart.job_id == job.id)):
        part = session.get(Part, jp.part_id)
        part.stock_qty = max(0, part.stock_qty - jp.quantity)
        if erp is not None:
            erp.goods_issue(part.sku, jp.quantity, f"job {job.id}")
        used.append({"sku": part.sku, "qty": jp.quantity})
    session.flush()
    return used
