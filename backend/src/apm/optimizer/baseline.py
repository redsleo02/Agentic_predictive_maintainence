"""Naive dispatcher, the benchmark for the optimizer.

What a dispatcher without decision support typically does:
- Work through the jobs from highest failure risk to lowest (no economics: ignores
  downtime cost, criticality and contract value).
- Send the nearest technician with the right skill, at the next free slot.
- Regular weekday hours only; respects absences, customer blackouts and part
  availability, but not the machines' production schedules.
"""

from __future__ import annotations

from apm.optimizer.model import DAY, Plan, Visit, road_km, travel_minutes
from apm.optimizer.problem import Problem


def naive_plan(problem: Problem) -> Plan:
    techs = {t.id: t for t in problem.technicians}
    shifts = [s for s in problem.shifts if not s.saturday]
    # state per shift: (minute when free, current lat, current lon)
    state = {(s.tech_id, s.day): (s.start, techs[s.tech_id].lat, techs[s.tech_id].lon)
             for s in shifts}  # fmt: skip
    visits: list[Visit] = []
    unscheduled: list[str] = []

    # Confirmed appointments stay where they are; free time starts after them.
    for job in (j for j in problem.jobs if j.fixed):
        day = job.fixed_start // DAY
        key = (job.fixed_tech_id, day)
        if key not in state:
            unscheduled.append(job.key)
            continue
        end = job.fixed_start + job.duration
        visits.append(Visit(job.key, job.fixed_tech_id, day, job.fixed_start, end))
        state[key] = (max(state[key][0], end), job.lat, job.lon)

    open_jobs = [j for j in problem.jobs if not j.fixed]
    for job in sorted(open_jobs, key=lambda j: (not j.machine_down, -j.p_fail_30d)):
        candidates = sorted(
            (t for t in techs.values() if job.skill is None or job.skill in t.skills),
            key=lambda t: road_km(t.lat, t.lon, job.lat, job.lon),
        )
        placed = False
        for day in range(problem.horizon_days):
            if day < job.earliest_day or not job.day_allowed(day):
                continue
            for t in candidates:
                s = next((s for s in shifts if s.tech_id == t.id and s.day == day), None)
                if s is None:
                    continue
                free, lat, lon = state[(t.id, day)]
                start = free + travel_minutes(road_km(lat, lon, job.lat, job.lon))
                end = start + job.duration
                home = travel_minutes(road_km(job.lat, job.lon, t.lat, t.lon))
                if end + home <= s.end:
                    visits.append(Visit(job.key, t.id, day, start, end))
                    state[(t.id, day)] = (end, job.lat, job.lon)
                    placed = True
                    break
            if placed:
                break
        if not placed:
            unscheduled.append(job.key)
    return Plan("naive", problem.plan_start, problem.horizon_days,
                sorted(visits, key=lambda v: (v.start, v.tech_id)), unscheduled)  # fmt: skip
