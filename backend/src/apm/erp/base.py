"""ERP adapter interface. The planning system only talks to SAP through this."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class Delivery:
    reference: str  # purchase requisition / order number in the ERP
    sku: str
    quantity: int
    delivered_on: date


class ErpAdapter(Protocol):
    name: str

    def ensure_materials(self, stock: dict[str, int]) -> None:
        """Make sure every material exists (mock: seed initial stock)."""

    def get_stock(self) -> dict[str, int]:
        """Unrestricted stock per material number (SKU)."""

    def create_purchase_requisition(self, sku: str, quantity: int, delivery_date: date,
                                    note: str) -> str:  # fmt: skip
        """Create a purchase requisition; returns its number."""

    def goods_issue(self, sku: str, quantity: int, reference: str) -> None:
        """Book parts consumed by a maintenance job."""

    def receive_deliveries(self, until: date) -> list[Delivery]:
        """Goods receipts for open requisitions due until ``until``."""
