"""Closed-loop comparison of maintenance strategies on the simulated fleet.

All strategies face the *same* machines and the *same* failure events (same random seeds).
They differ only in what maintenance they do:

- **reactive**: nothing until a machine breaks down; then a corrective repair.
- **preventive**: a standard service every ``service_interval_h`` running hours (air filter,
  oil + oil filter, separator, cooler cleaning). It prevents a breakdown if the service happens
  while that failure is developing. Bearings, valves, motors and dryers are not covered.
- **predictive** (this system): every Monday the ML analyzer assesses the fleet with the data
  known at that time, the optimizer plans the week, and the visits are carried out. A visit
  prevents a breakdown if it happens while the predicted failure mode is developing on that
  machine. The technician also runs the inspection checklist and fixes any other fault that
  is developing on the machine. A visit without any developing fault (false alarm) still stops
  the machine; the parts brought along go back to stock. After every week the telemetry of
  machines that were visited is re-simulated, so next
  week's assessment sees the repair.

Corrective repairs after a breakdown work the same way in all strategies (contract response
time + repair time). The ML model is trained once on the history before the evaluation window.

Costs (CHF), identical for all strategies:
- breakdown: lost production (scheduled operating hours while down x downtime cost/h x
  criticality factor) + emergency call-out + repair labour at overtime rate + travel + parts.
  A breakdown repair takes longer and needs more parts than fixing the same fault early:
  troubleshooting without data, and consequential damage (a seized bearing damages the airend,
  overheating degrades seals and the motor). Industry rule of thumb: an unplanned repair costs
  3-5x a planned one.
- planned visit: labour + travel (+ overtime and Saturday premiums for the predictive plan)
  + parts + lost production if the machine has to stop during scheduled operation
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.analysis.data import RunData
from apm.analysis.ml import MLAnalyzer
from apm.catalog import required_parts
from apm.db.models import FailureMode, Machine, Technician
from apm.optimizer import build_problem, score_plan, solve
from apm.optimizer.model import (
    CRITICALITY_FACTOR,
    EMERGENCY_CALLOUT,
    KM_COST,
    OVERTIME_FACTOR,
    road_km,
    travel_minutes,
)
from apm.optimizer.problem import assessments_from_frame
from apm.pipeline import build_labels, machine_daily_features
from apm.simulator import FailureEvent, load_specs, sample_events, schedule_mask, simulate_machine
from apm.simulator.machine import MachineSpec

TECH_RATE = 76.0  # CHF/h, average technician cost
CORRECTIVE_LABOUR_FACTOR = 1.6  # troubleshooting + consequential repairs after a breakdown
CORRECTIVE_PARTS_FACTOR = 3.0  # consequential damage: more and more expensive parts
PREVENTIVE_DURATION_H = 3.0
SERVICE_MODES = ("AIR_FILTER_CLOG", "OIL_DEGRADATION", "OIL_SEPARATOR_CLOG", "COOLER_FOULING")


@dataclass
class StrategyResult:
    name: str
    weeks: int
    breakdowns: int = 0
    prevented: int = 0
    visits: int = 0
    visits_without_finding: int = 0  # no developing fault of the expected kind
    visits_wrong_diagnosis: int = 0  # fixed a different fault than predicted (checklist)
    unplanned_downtime_h: float = 0.0  # scheduled operating hours lost to breakdowns
    planned_stop_h: float = 0.0  # scheduled operating hours lost to planned maintenance
    scheduled_h: float = 0.0
    technician_h: float = 0.0
    costs: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    weekly_cost: list[float] = field(default_factory=list)
    # (events, visits, extra costs) behind the result: lets `account` be re-run on a sub-period
    ledger: tuple = field(default=(), repr=False)

    @property
    def availability(self) -> float:
        return (
            1 - self.unplanned_downtime_h / self.scheduled_h if self.scheduled_h else float("nan")
        )

    @property
    def total_cost(self) -> float:
        return sum(self.costs.values())

    @property
    def service_cost(self) -> float:
        return sum(v for k, v in self.costs.items() if not k.startswith("production"))


@dataclass
class PlannedVisit:
    machine_id: int
    start: datetime
    end: datetime
    found_fault: bool
    labour_chf: float
    parts_chf: float
    other_fault: bool = False  # another failure mode was developing on the machine


class FleetSim:
    """Re-creates the simulation run so single machines can be re-simulated with repairs."""

    def __init__(self, session: Session, data: RunData):
        run = data.run
        self.session = session
        self.run = run
        self.seed = run.seed
        freq = f"{run.freq_minutes}min"
        self.index = pd.date_range(run.start, run.reference_date, freq=freq, inclusive="left")
        full_index = pd.date_range(run.start, run.lookahead_end, freq=freq, inclusive="left")
        step_h = run.freq_minutes / 60
        self.specs: dict[int, MachineSpec] = {}
        self.sample_specs: dict[int, MachineSpec] = {}
        self.events: dict[int, list[FailureEvent]] = {}
        self.expected_h: dict[int, float] = {}
        for spec in load_specs(session):
            rng = np.random.default_rng([self.seed, spec.machine_id])
            sched_full = schedule_mask(full_index, spec.weekly_hours, spec.usage_pattern)
            self.expected_h[spec.machine_id] = sched_full.sum() * step_h
            events = sample_events(spec, run.start, run.lookahead_end,
                                   self.expected_h[spec.machine_id], rng)  # fmt: skip
            rh_start = max(0.0, spec.running_hours_at_start
                           - sched_full[: len(self.index)].sum() * step_h)  # fmt: skip
            self.sample_specs[spec.machine_id] = spec
            self.specs[spec.machine_id] = replace(spec, running_hours_at_start=rh_start)
            self.events[spec.machine_id] = events
        self.infos = {m.machine_id: m for m in data.machines}
        self.machines = {m.id: m for m in session.scalars(select(Machine))}
        techs = session.scalars(select(Technician)).all()
        self.nearest_km = {
            mid: min(road_km(t.lat, t.lon, m.site.lat, m.site.lon) for t in techs)
            for mid, m in self.machines.items()
        }
        self.modes = {fm.code: fm for fm in session.scalars(select(FailureMode))}
        self._parts_cost: dict[tuple[int, str], float] = {}

    def fresh_events(self) -> dict[int, list[FailureEvent]]:
        return {mid: [replace(e) for e in evs] for mid, evs in self.events.items()}

    def telemetry(self, mid: int, events: list[FailureEvent], stops) -> pd.DataFrame:
        rng = np.random.default_rng([self.seed, mid])
        # Consume the same random draws as the original run before simulating.
        sample_events(self.sample_specs[mid], self.run.start, self.run.lookahead_end,
                      self.expected_h[mid], rng)  # fmt: skip
        return simulate_machine(self.specs[mid], self.index, events, rng, stops=stops)

    def parts_cost(self, mid: int, mode: str) -> float:
        key = (self.machines[mid].model_id, mode)
        if key not in self._parts_cost:
            parts = required_parts(self.session, self.machines[mid].model, self.modes[mode]) or []
            self._parts_cost[key] = sum(p.unit_cost_chf * q for p, q in parts)
        return self._parts_cost[key]

    def round_trip_chf(self, mid: int) -> float:
        km = 2 * self.nearest_km[mid]
        return km * KM_COST + travel_minutes(km) / 60 * TECH_RATE

    def loss_per_h(self, mid: int) -> float:
        m = self.machines[mid]
        return m.site.customer.downtime_cost_chf_per_h * CRITICALITY_FACTOR[m.criticality]


# --------------------------------------------------------------------------- accounting


def _scheduled_hours(fs: FleetSim, mid: int, a: datetime, b: datetime) -> float:
    if b <= a:
        return 0.0
    idx = pd.date_range(a, b, freq="15min", inclusive="left")
    m = fs.machines[mid]
    return float(schedule_mask(idx, m.usage_schedule.weekly_hours,
                               m.usage_schedule.pattern).sum()) / 4  # fmt: skip


def account(
    name: str,
    fs: FleetSim,
    events: dict[int, list[FailureEvent]],
    visits: list[PlannedVisit],
    extra_costs: list[tuple[datetime, str, float]],
    w0: datetime,
    w1: datetime,
) -> StrategyResult:
    weeks = (w1 - w0).days // 7
    r = StrategyResult(name=name, weeks=weeks, weekly_cost=[0.0] * weeks)
    r.ledger = (events, visits, extra_costs)

    def book(when: datetime, category: str, amount: float) -> None:
        r.costs[category] += amount
        r.weekly_cost[min(max((when - w0).days // 7, 0), weeks - 1)] += amount

    for mid in fs.machines:
        r.scheduled_h += _scheduled_hours(fs, mid, w0, w1)
        for e in events[mid]:
            if not (w0 <= e.failure < w1):
                continue
            if e.prevented:
                r.prevented += 1
                continue
            r.breakdowns += 1
            down_h = _scheduled_hours(fs, mid, e.failure, min(e.restored, w1))
            r.unplanned_downtime_h += down_h
            repair_h = fs.modes[e.failure_mode].repair_duration_h
            repair_h *= CORRECTIVE_LABOUR_FACTOR
            r.technician_h += repair_h + travel_minutes(2 * fs.nearest_km[mid]) / 60
            book(e.failure, "production_loss_breakdowns", down_h * fs.loss_per_h(mid))
            book(e.failure, "emergency_callouts", EMERGENCY_CALLOUT)
            book(e.failure, "repair_labour", repair_h * TECH_RATE * OVERTIME_FACTOR)
            book(e.failure, "travel", fs.round_trip_chf(mid))
            book(e.failure, "parts", CORRECTIVE_PARTS_FACTOR * fs.parts_cost(mid, e.failure_mode))
    for v in visits:
        if not (w0 <= v.start < w1):
            continue
        r.visits += 1
        r.visits_without_finding += not v.found_fault
        r.visits_wrong_diagnosis += v.found_fault and v.other_fault
        stop_h = _scheduled_hours(fs, v.machine_id, v.start, v.end)
        r.planned_stop_h += stop_h
        r.technician_h += (v.end - v.start).total_seconds() / 3600
        book(v.start, "production_loss_planned", stop_h * fs.loss_per_h(v.machine_id))
        book(v.start, "planned_labour", v.labour_chf)
        book(v.start, "parts", v.parts_chf)
    for when, category, amount in extra_costs:
        if w0 <= when < w1:
            book(when, category, amount)
    return r


def _match(events: list[FailureEvent], mode: str | None, when: datetime, modes=None):
    """A developing (not yet failed, not yet repaired) event the visit can fix."""
    for e in events:
        if e.prevented or not (e.onset <= when < e.failure):
            continue
        if (mode is not None and e.failure_mode == mode) or (modes and e.failure_mode in modes):
            return e
    return None


# --------------------------------------------------------------------------- strategies


def run_reactive(fs: FleetSim, w0: datetime, w1: datetime) -> StrategyResult:
    return account("reactive", fs, fs.fresh_events(), [], [], w0, w1)


def run_preventive(fs: FleetSim, data: RunData, w0: datetime, w1: datetime) -> StrategyResult:
    """Standard service each time running hours cross a multiple of the service interval."""
    tel = pd.read_parquet(data.run.telemetry_path, columns=["ts", "machine_id", "running_hours"])
    events = fs.fresh_events()
    visits, extra = [], []
    for mid, m in fs.machines.items():
        interval = m.model.service_interval_h
        t = tel[tel.machine_id == mid]
        rh = t.running_hours.to_numpy()
        due_idx = np.nonzero(np.diff(np.floor(rh / interval)) > 0)[0] + 1
        for i in due_idx:
            due = t.ts.iloc[i].to_pydatetime()
            if not (w0 <= due < w1):
                continue
            start = _next_slot(fs, mid, due)
            end = start + timedelta(hours=PREVENTIVE_DURATION_H)
            found = False
            for mode in SERVICE_MODES:
                e = _match(events[mid], mode, start)
                if e is not None:
                    e.repair_start, e.repair_end = start, end
                    found = True
            parts = sum(fs.parts_cost(mid, mode) for mode in SERVICE_MODES
                        if mode in fs.sample_specs[mid].failure_modes)  # fmt: skip
            visits.append(PlannedVisit(mid, start, end, found,
                                       PREVENTIVE_DURATION_H * TECH_RATE, parts))  # fmt: skip
            extra.append((start, "travel", fs.round_trip_chf(mid)))
    return account("preventive", fs, events, visits, extra, w0, w1)


def _next_slot(fs: FleetSim, mid: int, due: datetime) -> datetime:
    """First weekday slot 07:00-16:00 within 7 days in which the machine is idle for the whole
    service; otherwise the next weekday at 07:00 (production stop)."""
    day = due.replace(hour=0, minute=0, second=0, microsecond=0)
    fallback = None
    for d in range(1, 8):
        date = day + timedelta(days=d)
        if date.weekday() > 4:
            continue
        fallback = fallback or date + timedelta(hours=7)
        for h in range(7, 14):
            start = date + timedelta(hours=h)
            if (
                _scheduled_hours(fs, mid, start, start + timedelta(hours=PREVENTIVE_DURATION_H))
                == 0
            ):
                return start
    return fallback


def run_predictive(
    fs: FleetSim,
    data: RunData,
    mondays: list[pd.Timestamp],
    w1: datetime,
    time_limit_s: int = 3,
    threshold: float = 0.5,
    progress=None,
) -> StrategyResult:
    events = fs.fresh_events()
    stops: dict[int, list[tuple[datetime, datetime]]] = defaultdict(list)
    feats = {mid: g.reset_index(drop=True) for mid, g in data.features.groupby("machine_id")}

    t0 = mondays[0]
    labels = build_labels(data.features, data.events, known_until=t0)
    hist = (data.features["date"] + pd.Timedelta(days=1) <= t0).to_numpy()
    model = MLAnalyzer().fit(data.features[hist].reset_index(drop=True),
                             labels[hist].reset_index(drop=True))  # fmt: skip
    techs = {t.id: t for t in fs.session.scalars(select(Technician))}

    visits: list[PlannedVisit] = []
    extra: list[tuple[datetime, str, float]] = []
    for k, monday in enumerate(mondays):
        day = monday - pd.Timedelta(days=1)
        rows = pd.concat([f[f["date"] == day] for f in feats.values()], ignore_index=True)
        pred = model.predict(rows, explain_rows=False)
        frame = pd.concat([rows[["machine_id", "down_now"]], pred], axis=1)
        frame.loc[frame.down_now, ["failure_mode"]] = "DOWN"
        # A machine visited since Friday has no sensor data yet that shows the repair (many
        # plants stand still at the weekend), so its assessment is outdated.
        recent = {v.machine_id for v in visits if v.start >= monday - pd.Timedelta(days=3)}
        assessments = [a for a in assessments_from_frame(frame)
                       if not a.down and a.machine_id not in recent]  # fmt: skip
        problem = build_problem(fs.session, monday.to_pydatetime(), 6, threshold, assessments)
        if problem.jobs:
            plan = solve(problem, time_limit_s)
            score = score_plan(problem, plan)
            when = monday.to_pydatetime()
            extra += [(when, "travel", score.travel_cost), (when, "overtime", score.overtime_cost),
                      (when, "saturday_premium", score.saturday_cost)]  # fmt: skip
            jobs = {j.key: j for j in problem.jobs}
            changed = set()
            for v in plan.visits:
                job = jobs[v.job_key]
                start, end = plan.at(v.start), plan.at(v.end)
                if start >= w1:
                    continue
                e = _match(events[job.machine_id], job.failure_mode, start)
                other = False
                if e is None:
                    # Inspection checklist: the sensor data shows which signals are off, so the
                    # technician also finds a different fault that is developing.
                    e = _match(events[job.machine_id], None, start, modes=set(fs.modes))
                    other = e is not None
                if e is not None:
                    e.repair_start, e.repair_end = start, end
                    parts = fs.parts_cost(job.machine_id, e.failure_mode)
                else:
                    stops[job.machine_id].append((start, end))
                    parts = 0.0  # false alarm: inspection only, parts go back to stock
                labour = job.duration / 60 * techs[v.tech_id].hourly_cost_chf
                visits.append(
                    PlannedVisit(job.machine_id, start, end, e is not None, labour, parts, other)
                )
                changed.add(job.machine_id)
            for mid in changed:
                tel = fs.telemetry(mid, events[mid], stops[mid])
                feats[mid] = machine_daily_features(tel, fs.infos[mid])
        if progress:
            progress(k + 1, len(mondays), len(problem.jobs))
    return account("predictive", fs, events, visits, extra, mondays[0].to_pydatetime(), w1)


def evaluate_strategies(
    session: Session, data: RunData, weeks: int = 16, time_limit_s: int = 3, progress=None
) -> list[StrategyResult]:
    ref = pd.Timestamp(data.run.reference_date)
    first = ref - pd.Timedelta(days=ref.weekday())
    if first == ref:
        first -= pd.Timedelta(weeks=1)
    mondays = [first - pd.Timedelta(weeks=k) for k in range(weeks - 1, -1, -1)]
    w0, w1 = mondays[0].to_pydatetime(), (mondays[-1] + pd.Timedelta(weeks=1)).to_pydatetime()
    w1 = min(w1, ref.to_pydatetime())
    fs = FleetSim(session, data)
    return [
        run_reactive(fs, w0, w1),
        run_preventive(fs, data, w0, w1),
        run_predictive(fs, data, mondays, w1, time_limit_s, progress=progress),
    ]
