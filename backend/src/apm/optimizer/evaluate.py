"""Score a plan with the same cost model for every planner."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from apm.optimizer.model import (
    KM_COST,
    OVERTIME_FACTOR,
    Plan,
    road_km,
    travel_minutes,
)
from apm.optimizer.problem import Problem


@dataclass
class PlanScore:
    name: str
    jobs_total: int
    jobs_scheduled: int
    code_red_total: int
    code_red_scheduled: int
    code_red_hours_to_start: float  # mean, from planning start
    before_predicted_failure: float  # share of jobs with a deadline that meet it
    in_idle_window: float  # share of predictive visits without production stop
    production_stop_h: float
    travel_km: float
    travel_cost: float
    overtime_cost: float
    saturday_cost: float
    production_loss: float
    waiting_risk_cost: float
    unscheduled_risk_cost: float
    priority_served: float  # share of total priority (EUR) that got a slot

    @property
    def service_cost(self) -> float:
        return self.travel_cost + self.overtime_cost + self.saturday_cost

    @property
    def total_cost(self) -> float:
        return (self.service_cost + self.production_loss + self.waiting_risk_cost
                + self.unscheduled_risk_cost)  # fmt: skip


def score_plan(problem: Problem, plan: Plan) -> PlanScore:
    jobs = {j.key: j for j in problem.jobs}
    techs = {t.id: t for t in problem.technicians}
    shifts = {(s.tech_id, s.day): s for s in problem.shifts}

    routes = defaultdict(list)
    for v in plan.visits:
        routes[(v.tech_id, v.day)].append(v)

    km = travel = overtime = saturday = 0.0
    for (tid, day), visits in routes.items():
        t, s = techs[tid], shifts[(tid, day)]
        visits.sort(key=lambda v: v.start)
        lat, lon, end = t.lat, t.lon, s.start
        for v in visits:
            j = jobs[v.job_key]
            k = road_km(lat, lon, j.lat, j.lon)
            km += k
            travel += k * KM_COST + travel_minutes(k) / 60 * t.hourly_cost
            lat, lon, end = j.lat, j.lon, v.end
        k = road_km(lat, lon, t.lat, t.lon)
        km += k
        travel += k * KM_COST + travel_minutes(k) / 60 * t.hourly_cost
        back = end + travel_minutes(k)
        overtime += max(0, back - s.end) / 60 * t.hourly_cost * OVERTIME_FACTOR
        saturday += s.fixed_cost

    prod_min = loss = waiting = 0.0
    idle_visits = predictive_visits = 0
    deadlines = deadlines_met = 0
    cr_starts = []
    for v in plan.visits:
        j = jobs[v.job_key]
        overlap = j.production_overlap(v.start, v.end)
        prod_min += overlap
        loss += overlap * j.production_loss_per_min
        waiting += v.start * j.waiting_cost_per_min
        if not j.machine_down:
            predictive_visits += 1
            idle_visits += overlap == 0
        if j.deadline_day is not None:
            deadlines += 1
            deadlines_met += v.day <= j.deadline_day
        if j.is_code_red:
            cr_starts.append(v.start / 60)
    for key in plan.unscheduled:
        if j := jobs.get(key):
            if j.deadline_day is not None:
                deadlines += 1
    planned = {v.job_key for v in plan.visits}
    total_priority = sum(j.priority_eur for j in problem.jobs) or 1.0
    return PlanScore(
        name=plan.name,
        jobs_total=len(problem.jobs),
        jobs_scheduled=len(planned),
        code_red_total=sum(j.is_code_red for j in problem.jobs),
        code_red_scheduled=len(cr_starts),
        code_red_hours_to_start=sum(cr_starts) / len(cr_starts) if cr_starts else float("nan"),
        before_predicted_failure=deadlines_met / deadlines if deadlines else float("nan"),
        in_idle_window=idle_visits / predictive_visits if predictive_visits else float("nan"),
        production_stop_h=prod_min / 60,
        travel_km=km,
        travel_cost=travel,
        overtime_cost=overtime,
        saturday_cost=saturday,
        production_loss=loss,
        waiting_risk_cost=waiting,
        # Same as the solver's skip penalty: expected loss of not handling the job.
        unscheduled_risk_cost=sum(jobs[k].priority_eur for k in plan.unscheduled if k in jobs),
        priority_served=sum(jobs[k].priority_eur for k in planned) / total_priority,
    )
