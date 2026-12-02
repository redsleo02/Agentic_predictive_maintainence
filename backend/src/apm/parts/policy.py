"""Reorder policy: periodic review with an order-up-to level (R, S), safety stock from the
forecast, reorder point from the lead time.

For each part, reviewed weekly (R = 7 days) with supplier lead time L:

- protection window = L + R; mu = expected demand in it (from the forecast)
- safety stock SS = z x sqrt(mu) (Poisson demand), z = 1.65 for a 95 % service level,
  at least the part's configured minimum safety stock
- reorder point ROP = demand during L + SS
- order-up-to level S = mu + SS
- inventory position IP = stock on hand + open orders (proposed, approved, ordered)
- if IP < ROP: order S - IP (rounded up). The latest order date is the date when projected
  stock would fall below the safety stock, minus the lead time (just in time).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from apm.parts.forecast import WEEKS, PartForecast

Z_95 = 1.65
REVIEW_DAYS = 7


@dataclass
class Recommendation:
    part_id: int
    sku: str
    stock: int
    on_order: int
    safety_stock: float
    reorder_point: float
    order_up_to: float
    inventory_position: int
    order_qty: int
    order_by: date | None  # latest order date to avoid dropping below safety stock
    stockout_week: int | None  # first week where projected stock < 0 without new orders
    projected: list[float]  # stock at the end of each week, incl. open orders, without new orders
    urgent: bool  # a planned job waits for this part


def _window_demand(weekly: list[float], days: int) -> float:
    full, rest = divmod(days, 7)
    total = sum(weekly[: min(full, WEEKS)])
    if full < WEEKS:
        total += weekly[full] * rest / 7
    return total


def recommend(
    fc: PartForecast,
    stock: int,
    lead_time_days: int,
    min_safety_stock: int,
    on_order: int,
    arrivals: list[float],
    now: datetime,
    waiting_jobs: int = 0,
) -> Recommendation:
    """``arrivals``: open order quantities arriving per week."""
    weekly = fc.total
    mu_lead = _window_demand(weekly, lead_time_days)
    mu = _window_demand(weekly, lead_time_days + REVIEW_DAYS)
    ss = max(Z_95 * math.sqrt(mu), float(min_safety_stock))
    rop = mu_lead + ss
    s_level = mu + ss
    ip = stock + on_order
    qty = max(0, math.ceil(s_level - ip)) if ip < rop else 0

    projected, level = [], float(stock)
    stockout = below_ss = None
    for w in range(WEEKS):
        level += arrivals[w] - weekly[w]
        projected.append(round(level, 2))
        if stockout is None and level < 0:
            stockout = w
        if below_ss is None and level < ss:
            below_ss = w
    order_by = None
    if qty > 0 or below_ss is not None:
        when = now + timedelta(days=7 * (below_ss if below_ss is not None else 0) - lead_time_days)
        order_by = max(when, now).date()
    return Recommendation(
        part_id=fc.part_id, sku=fc.sku, stock=stock, on_order=on_order,
        safety_stock=round(ss, 2), reorder_point=round(rop, 2), order_up_to=round(s_level, 2),
        inventory_position=ip, order_qty=qty, order_by=order_by, stockout_week=stockout,
        projected=projected, urgent=waiting_jobs > 0,
    )  # fmt: skip
