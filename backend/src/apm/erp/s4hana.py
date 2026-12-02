"""Where a real SAP S/4HANA connection would plug in (not implemented).

The adapter would use SAP's standard OData APIs (SAP API Business Hub), authenticated with
OAuth 2.0 client credentials or a communication user:

- Stock:                 ``API_MATERIAL_STOCK_SRV`` -> ``A_MatlStkInAcctMod``
                         (filter by plant and storage location, unrestricted stock)
- Purchase requisitions: ``API_PURCHASEREQ_PROCESS_SRV`` -> POST ``A_PurchaseRequisitionHeader``
                         with items (material, quantity, plant, delivery date)
- Goods issue for a job: ``API_MATERIAL_DOCUMENT_SRV`` -> POST ``A_MaterialDocumentHeader``
                         (movement type 261 against the maintenance order, or 201 to a cost
                         center)
- Goods receipts:        read ``API_MATERIAL_DOCUMENT_SRV`` (movement type 101) or the
                         purchase order history of the follow-on purchase orders

Mapping: SKU -> SAP material number, a fixed plant / storage location for the service
warehouse, units of measure as in the material master.
"""

from __future__ import annotations

from datetime import date

from apm.erp.base import Delivery


class S4HanaAdapter:
    name = "s4hana"

    def __init__(self, base_url: str, plant: str, storage_location: str):
        self.base_url = base_url
        self.plant = plant
        self.storage_location = storage_location

    def _todo(self):
        raise NotImplementedError("S/4HANA connection not implemented; use MockSapAdapter")

    def ensure_materials(self, stock: dict[str, int]) -> None:
        self._todo()

    def get_stock(self) -> dict[str, int]:
        self._todo()

    def create_purchase_requisition(self, sku: str, quantity: int, delivery_date: date,
                                    note: str) -> str:  # fmt: skip
        self._todo()

    def goods_issue(self, sku: str, quantity: int, reference: str) -> None:
        self._todo()

    def receive_deliveries(self, until: date) -> list[Delivery]:
        self._todo()
