"""Planning data model and cost assumptions.

Time is measured in **minutes from the planning start** (Monday 00:00 of the planning
week). All costs are in CHF.

Cost assumptions (realistic placeholders for a German field-service organisation):
- Travel: road distance ≈ 1.3 × straight-line distance, average 75 km/h,
  0.45 CHF/km vehicle cost plus the technician's hourly rate for travel time.
- Overtime: +50 % on the hourly rate after 16:00 (at most until 19:00, for long repairs).
  Saturday shifts (07:00-13:00) cost a fixed 250 CHF premium on top.
- Breakdown impact = customer downtime cost/h × criticality factor ×
  (SLA response time + repair time) + 800 CHF emergency call-out.
- Maintenance during production stops production for the repair duration:
  downtime cost/h × criticality factor × duration. Backup compressors soften this
  (criticality 1 = backup machine).
- Contract tier weights express contract value in the priority
  (basic 1.0, standard 1.2, premium 1.5).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

KM_COST = 0.45
SPEED_KMH = 75.0
ROAD_FACTOR = 1.3
OVERTIME_FACTOR = 1.5
SATURDAY_PREMIUM = 250.0
EMERGENCY_CALLOUT = 800.0
WORKDAY = (7 * 60, 16 * 60)  # 07:00 - 16:00
MAX_OVERTIME_END = 19 * 60
SATURDAY = (7 * 60, 13 * 60)
CRITICALITY_FACTOR = {1: 0.15, 2: 0.5, 3: 1.0}
TIER_WEIGHT = {"basic": 1.0, "standard": 1.2, "premium": 1.5}

DAY = 24 * 60


def road_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return ROAD_FACTOR * 2 * r * math.asin(math.sqrt(a))


def travel_minutes(km: float) -> int:
    return int(round(km / SPEED_KMH * 60))


@dataclass
class Technician:
    id: int
    name: str
    lat: float
    lon: float
    skills: frozenset[str]
    hourly_cost: float
    absent_days: frozenset[int] = frozenset()  # day indices in the horizon


@dataclass(frozen=True)
class Shift:
    """One technician on one day: a 'vehicle' in the routing model."""

    tech_id: int
    day: int  # day index from planning start (0 = Monday)
    start: int  # minute from planning start
    end: int  # regular end
    max_end: int  # latest end incl. overtime
    fixed_cost: float  # e.g. Saturday premium
    saturday: bool = False


@dataclass
class PlanningJob:
    key: str
    machine_id: int
    customer: str
    contract_tier: str
    lat: float
    lon: float
    kind: str  # "predictive" | "corrective"
    failure_mode: str | None
    skill: str | None  # None = any technician
    duration: int  # minutes on site
    parts: list[tuple[int, str, int]]  # (part_id, sku, qty)
    earliest_day: int  # first day all parts are available
    deadline_day: int | None  # last day before predicted failure (None = beyond horizon)
    blocked_days: frozenset[int]  # customer blackout days
    production: list[tuple[int, int]]  # machine production intervals (minutes)
    p_fail_7d: float
    p_fail_30d: float
    rul_days: float | None
    impact_chf: float  # cost of a breakdown
    priority_chf: float  # risk-weighted, contract-weighted impact
    waiting_cost_per_min: float
    production_loss_per_min: float  # cost of stopping the machine for maintenance
    is_code_red: bool
    machine_down: bool
    reason: str
    shortages: list[str] = field(default_factory=list)
    # Confirmed appointment: must happen with this technician at this minute.
    fixed_tech_id: int | None = None
    fixed_start: int | None = None
    job_id: int | None = None  # existing MaintenanceJob row (fixed jobs)
    # Days the customer explicitly declined: closed even for Code Red jobs.
    hard_blocked_days: frozenset[int] = frozenset()
    # Priority factor from the planning agent (already applied to priority_chf).
    agent_factor: float = 1.0
    agent_reason: str | None = None

    def day_allowed(self, day: int) -> bool:
        if self.is_code_red:
            return day not in self.hard_blocked_days
        return day not in self.blocked_days

    @property
    def skip_cost(self) -> float:
        """Cost of not visiting this week: the breakdown risk, plus the production stop for
        the repair, which is only postponed (weighted with the chance that it is needed)."""
        stop = 0.0 if self.machine_down else self.production_loss_per_min * self.duration
        return self.priority_chf + stop * self.p_fail_30d

    @property
    def fixed(self) -> bool:
        return self.fixed_start is not None

    def idle_windows(self, horizon: int) -> list[tuple[int, int]]:
        """Intervals in [0, horizon) when the machine is not scheduled to produce."""
        windows, t = [], 0
        for a, b in sorted(self.production):
            if a > t:
                windows.append((t, a))
            t = max(t, b)
        if t < horizon:
            windows.append((t, horizon))
        return windows

    def production_overlap(self, start: int, end: int) -> int:
        if self.machine_down:
            return 0
        return sum(max(0, min(end, b) - max(start, a)) for a, b in self.production)


@dataclass
class Visit:
    job_key: str
    tech_id: int
    day: int
    start: int
    end: int


@dataclass
class Plan:
    name: str
    plan_start: datetime
    horizon_days: int
    visits: list[Visit]
    unscheduled: list[str]

    def at(self, minute: int) -> datetime:
        return self.plan_start + timedelta(minutes=minute)
