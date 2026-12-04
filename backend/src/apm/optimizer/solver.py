"""Weekly maintenance scheduling as a vehicle routing problem (OR-Tools).

- **Vehicles** = technician shifts (one per technician and day, incl. optional Saturday
  shifts). Each route starts and ends at the technician's home base.
- **Nodes** = job variants. A job can be visited in one of two variants:
  *idle*: the work must fit completely into a window where the machine does not produce
  (no production loss), or *production*: any time, but the machine is stopped and the
  lost production is charged. Machines that are already down have one variant.
  The variants of a job form a disjunction: at most one is visited, and skipping the job
  costs its priority (the expected loss of not handling it this week).
- **Hard constraints**: technician skill, absences, customer blackout days (except Code
  Red, which then needs the customer's OK), part availability, working hours (overtime
  until 19:00 on weekdays).
- **Objective** (CHF, minimised): travel + overtime + Saturday premiums + production loss
  + risk of waiting (a cost per minute until the job starts, from the job's priority and
  remaining useful life) + priority of skipped jobs.
"""

from __future__ import annotations

from dataclasses import dataclass

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from apm.optimizer.model import (
    DAY,
    KM_COST,
    OVERTIME_FACTOR,
    Plan,
    PlanningJob,
    Visit,
    road_km,
    travel_minutes,
)
from apm.optimizer.problem import Problem

CENTS = 100
CODE_RED_PENALTY_FACTOR = 5
FIXED_PENALTY_CHF = 10_000_000


@dataclass(frozen=True)
class _Node:
    job: PlanningJob | None  # None = depot
    variant: str  # "depot" | "idle" | "production" | "any"
    lat: float
    lon: float


def _allowed_start_intervals(job: PlanningJob, horizon: int) -> list[tuple[int, int]]:
    """Start times for the idle variant: the whole job fits into an idle window."""
    return [(a, b - job.duration) for a, b in job.idle_windows(horizon) if b - a >= job.duration]


def solve(problem: Problem, time_limit_s: int = 10, name: str = "optimized") -> Plan:
    techs = {t.id: t for t in problem.technicians}
    tech_order = [t.id for t in problem.technicians]
    shifts = problem.shifts
    horizon = problem.horizon

    nodes = [_Node(None, "depot", techs[t].lat, techs[t].lon) for t in tech_order]
    job_nodes: dict[str, list[int]] = {}
    unscheduled: list[str] = []
    allowed: dict[int, list[int]] = {}
    for job in problem.jobs:
        if job.fixed:
            day = job.fixed_start // DAY
            vehicles = [
                v for v, s in enumerate(shifts) if s.tech_id == job.fixed_tech_id and s.day == day
            ]
        else:
            vehicles = [
                v for v, s in enumerate(shifts)
                if s.day >= job.earliest_day
                and job.day_allowed(s.day)
                and (job.skill is None or job.skill in techs[s.tech_id].skills)
            ]  # fmt: skip
        if not vehicles:
            unscheduled.append(job.key)
            continue
        variants = ["any"] if job.machine_down or job.fixed else ["idle", "production"]
        if "idle" in variants and not _allowed_start_intervals(job, horizon):
            variants.remove("idle")
        if not job.production and "production" in variants:
            variants.remove("production")
        idxs = []
        for var in variants:
            nodes.append(_Node(job, var, job.lat, job.lon))
            idxs.append(len(nodes) - 1)
            allowed[len(nodes) - 1] = vehicles
        job_nodes[job.key] = idxs

    n = len(nodes)
    km = [[road_km(a.lat, a.lon, b.lat, b.lon) for b in nodes] for a in nodes]
    tmin = [[travel_minutes(k) for k in row] for row in km]
    service = [nd.job.duration if nd.job else 0 for nd in nodes]
    entry_cost = [
        nd.job.production_loss_per_min * nd.job.duration if nd.variant == "production" else 0.0
        for nd in nodes
    ]

    starts = [tech_order.index(s.tech_id) for s in shifts]
    manager = pywrapcp.RoutingIndexManager(n, len(shifts), starts, starts)
    routing = pywrapcp.RoutingModel(manager)

    def time_cb(i: int, j: int) -> int:
        a, b = manager.IndexToNode(i), manager.IndexToNode(j)
        return service[a] + tmin[a][b]

    time_idx = routing.RegisterTransitCallback(time_cb)
    routing.AddDimension(time_idx, horizon, horizon, False, "Time")
    time_dim = routing.GetDimensionOrDie("Time")

    cost_cb_by_tech = {}
    for tid in tech_order:
        rate = techs[tid].hourly_cost

        def cost_cb(i: int, j: int, rate: float = rate) -> int:
            a, b = manager.IndexToNode(i), manager.IndexToNode(j)
            travel = km[a][b] * KM_COST + tmin[a][b] / 60 * rate
            return int(round((travel + entry_cost[b]) * CENTS))

        cost_cb_by_tech[tid] = routing.RegisterTransitCallback(cost_cb)

    for v, s in enumerate(shifts):
        tech = techs[s.tech_id]
        routing.SetArcCostEvaluatorOfVehicle(cost_cb_by_tech[s.tech_id], v)
        routing.SetFixedCostOfVehicle(int(s.fixed_cost * CENTS), v)
        time_dim.CumulVar(routing.Start(v)).SetRange(s.start, s.end)
        time_dim.CumulVar(routing.End(v)).SetRange(s.start, s.max_end)
        overtime_cents = int(round(OVERTIME_FACTOR * tech.hourly_cost / 60 * CENTS))
        time_dim.SetCumulVarSoftUpperBound(routing.End(v), s.end, overtime_cents)

    for key, idxs in job_nodes.items():
        job = next(j for j in problem.jobs if j.key == key)
        for node in idxs:
            index = manager.NodeToIndex(node)
            # Equivalent to SetAllowedVehiclesForIndex (whose Python binding is broken in
            # some OR-Tools releases); -1 keeps the node optional for the disjunction.
            routing.VehicleVar(index).SetValues([-1, *allowed[node]])
            cumul = time_dim.CumulVar(index)
            if job.fixed:
                cumul.SetRange(job.fixed_start, job.fixed_start)
            elif nodes[node].variant == "idle":
                ok = _allowed_start_intervals(job, horizon)
                cumul.SetRange(ok[0][0], ok[-1][1])
                for (_, b1), (a2, _) in zip(ok, ok[1:], strict=False):
                    if a2 > b1 + 1:
                        cumul.RemoveInterval(b1 + 1, a2 - 1)
            waiting = max(1, int(round(job.waiting_cost_per_min * CENTS)))
            time_dim.SetCumulVarSoftUpperBound(index, 0, waiting)
        penalty = job.priority_chf * (CODE_RED_PENALTY_FACTOR if job.is_code_red else 1)
        if job.machine_down:
            # Leaving a stopped machine unrepaired costs at least its production loss over the
            # whole horizon; otherwise a late repair could look worse than none at all.
            penalty = max(penalty, job.waiting_cost_per_min * horizon)
        if job.fixed:
            penalty = FIXED_PENALTY_CHF  # a confirmed appointment is kept whenever feasible
        routing.AddDisjunction(
            [manager.NodeToIndex(i) for i in idxs], int(round(penalty * CENTS)), 1
        )

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    )
    params.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    params.time_limit.seconds = time_limit_s
    solution = routing.SolveWithParameters(params)
    if solution is None:
        raise RuntimeError("No feasible plan found")

    visits: list[Visit] = []
    for v, s in enumerate(shifts):
        index = routing.Start(v)
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            nd = nodes[node]
            if nd.job is not None:
                start = solution.Value(time_dim.CumulVar(index))
                visits.append(Visit(nd.job.key, s.tech_id, s.day, start, start + nd.job.duration))
            index = solution.Value(routing.NextVar(index))
    planned = {vi.job_key for vi in visits}
    unscheduled += [k for k in job_nodes if k not in planned]
    return Plan(name, problem.plan_start, problem.horizon_days,
                sorted(visits, key=lambda x: (x.start, x.tech_id)), unscheduled)  # fmt: skip
