"""ERP integration (SAP): adapter interface, mock SAP and synchronisation."""

from __future__ import annotations

import os
from pathlib import Path

from apm.erp.base import Delivery, ErpAdapter
from apm.erp.mock_sap import MockSapAdapter
from apm.erp.sync import consume_job_parts, sync_erp

DEFAULT_MOCK_PATH = "data/sap_mock.json"


def get_erp() -> ErpAdapter:
    """The configured ERP adapter (``APM_SAP_MOCK_PATH``; only the mock exists so far)."""
    return MockSapAdapter(Path(os.environ.get("APM_SAP_MOCK_PATH", DEFAULT_MOCK_PATH)))


__all__ = [
    "Delivery",
    "ErpAdapter",
    "MockSapAdapter",
    "consume_job_parts",
    "get_erp",
    "sync_erp",
]
