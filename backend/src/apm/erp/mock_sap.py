"""A stand-in for SAP: a small JSON-file "ERP" with its own stock, requisitions and bookings.

It behaves like an external system: stock is mastered here, purchase requisitions get SAP-like
numbers, suppliers deliver on the requested date, and consumed parts are booked as goods
issues. Replace with ``S4HanaAdapter`` once a real system is available.
"""

from __future__ import annotations

import json
import threading
from datetime import date
from pathlib import Path

from apm.erp.base import Delivery

_LOCK = threading.Lock()


class MockSapAdapter:
    name = "mock-sap"

    def __init__(self, path: Path | str):
        self.path = Path(path)

    # ------------------------------------------------------------------ state

    def _load(self) -> dict:
        if not self.path.exists():
            return {"materials": {}, "requisitions": [], "goods_issues": [], "next_pr": 10000001}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _save(self, state: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    # ------------------------------------------------------------------ adapter API

    def ensure_materials(self, stock: dict[str, int]) -> None:
        with _LOCK:
            state = self._load()
            for sku, qty in stock.items():
                state["materials"].setdefault(sku, {"stock": int(qty)})
            self._save(state)

    def get_stock(self) -> dict[str, int]:
        return {sku: m["stock"] for sku, m in self._load()["materials"].items()}

    def create_purchase_requisition(self, sku: str, quantity: int, delivery_date: date,
                                    note: str) -> str:  # fmt: skip
        with _LOCK:
            state = self._load()
            if sku not in state["materials"]:
                raise ValueError(f"Material {sku} does not exist in SAP")
            ref = f"PR{state['next_pr']}"
            state["next_pr"] += 1
            state["requisitions"].append({"ref": ref, "sku": sku, "quantity": int(quantity),
                                          "delivery_date": delivery_date.isoformat(),
                                          "note": note, "status": "open"})  # fmt: skip
            self._save(state)
            return ref

    def goods_issue(self, sku: str, quantity: int, reference: str) -> None:
        with _LOCK:
            state = self._load()
            mat = state["materials"].setdefault(sku, {"stock": 0})
            mat["stock"] = max(0, mat["stock"] - int(quantity))
            state["goods_issues"].append({"sku": sku, "quantity": int(quantity),
                                          "reference": reference})  # fmt: skip
            self._save(state)

    def receive_deliveries(self, until: date) -> list[Delivery]:
        with _LOCK:
            state = self._load()
            out = []
            for pr in state["requisitions"]:
                due = date.fromisoformat(pr["delivery_date"])
                if pr["status"] == "open" and due <= until:
                    pr["status"] = "delivered"
                    state["materials"].setdefault(pr["sku"], {"stock": 0})
                    state["materials"][pr["sku"]]["stock"] += pr["quantity"]
                    out.append(Delivery(pr["ref"], pr["sku"], pr["quantity"], due))
            self._save(state)
            return out

    def open_requisitions(self) -> list[dict]:
        return [pr for pr in self._load()["requisitions"] if pr["status"] == "open"]
