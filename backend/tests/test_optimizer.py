from datetime import datetime

import pandas as pd
import pytest
from sqlalchemy import select

from apm.analysis import assess_fleet, load_run_data
from apm.db.models import JobPart, JobStatus, MaintenanceJob, Part
from apm.optimizer import (
    PlanningJob,
    Problem,
    Technician,
    build_problem,
    naive_plan,
    score_plan,
    solve,
    store_plan,
)
from apm.optimizer.benchmark import benchmark_markdown, run_benchmark
from apm.optimizer.model import DAY
from apm.optimizer.problem import (
    AssessmentInput,
    breakdown_chance_per_day,
    build_shifts,
    operating_share,
    production_intervals,
)
from apm.seed.fleet import USAGE_PATTERNS
from apm.simulator import run_fleet

MONDAY = datetime(2026, 11, 30)
HAMBURG = (53.5511, 9.9937)
BREMEN = (53.0793, 8.8017)


def tech(id=1, skills=("basic_service",), loc=HAMBURG, absent=()) -> Technician:
    return Technician(id, f"T{id}", *loc, frozenset(skills), 70.0, frozenset(absent))


def job(key="J1", pattern="two_shift", loc=BREMEN, **kw) -> PlanningJob:
    base = dict(
        key=key, machine_id=1, customer="C", contract_tier="standard", lat=loc[0], lon=loc[1],
        kind="predictive", failure_mode="AIR_FILTER_CLOG", skill="basic_service", duration=60,
        parts=[], earliest_day=0, deadline_day=None, blocked_days=frozenset(),
        production=production_intervals(USAGE_PATTERNS[pattern], MONDAY, 6),
        p_fail_7d=0.2, p_fail_30d=0.9, rul_days=14.0, impact_chf=20_000, priority_chf=10_000,
        waiting_cost_per_min=10_000 / (14 * DAY), production_loss_per_min=2_000 / 60 * 0.5,
        is_code_red=False, machine_down=False, reason="test",
    )  # fmt: skip
    return PlanningJob(**{**base, **kw})


def problem(jobs, techs=None) -> Problem:
    techs = techs or [tech()]
    return Problem(MONDAY, 6, jobs, techs, build_shifts(techs, MONDAY, 6))


def only_visit(plan):
    assert len(plan.visits) == 1, plan
    return plan.visits[0]


def test_optimizer_uses_idle_window_when_cheaper():
    # One-shift machine (06-14 on weekdays): idle from 14:00. Low waiting cost.
    p = problem([job(pattern="one_shift", waiting_cost_per_min=0.01)])
    v = only_visit(solve(p, 1))
    j = p.jobs[0]
    assert j.production_overlap(v.start, v.end) == 0
    naive = only_visit(naive_plan(p))
    assert j.production_overlap(naive.start, naive.end) > 0
    assert score_plan(p, solve(p, 1)).total_cost < score_plan(p, naive_plan(p)).total_cost


def test_urgent_job_is_done_early_even_during_production():
    # Very high waiting cost: better to stop production on Monday than to wait.
    p = problem([job(pattern="two_shift", waiting_cost_per_min=50.0, priority_chf=1e6)])
    v = only_visit(solve(p, 1))
    assert v.day == 0


def test_long_repair_far_away_fits_with_overtime():
    # 8 h bearing repair ~125 road km from the technician: needs overtime until ~18:20.
    techs = [tech(1, ("basic_service", "airend"), loc=BREMEN)]
    p = problem([job(skill="airend", duration=480, loc=HAMBURG, pattern="continuous")], techs)
    v = only_visit(solve(p, 1))
    assert score_plan(p, solve(p, 1)).overtime_cost > 0
    assert v.end - v.day * DAY > 16 * 60


def test_skill_constraint():
    techs = [tech(1, ("basic_service",)), tech(2, ("basic_service", "airend"), loc=BREMEN)]
    p = problem([job(skill="airend", failure_mode="BEARING_WEAR", duration=480,
                     loc=HAMBURG)], techs)  # fmt: skip
    assert only_visit(solve(p, 1)).tech_id == 2


def test_blackout_days_and_code_red():
    blocked = frozenset({0, 1, 2})
    p = problem([job(blocked_days=blocked, waiting_cost_per_min=0.5)])
    assert only_visit(solve(p, 1)).day >= 3
    assert only_visit(naive_plan(p)).day >= 3
    # Code Red may enter the blackout (and is then flagged for customer approval).
    p = problem([job(blocked_days=blocked, waiting_cost_per_min=50.0, is_code_red=True)])
    assert only_visit(solve(p, 1)).day == 0


def test_parts_lead_time_and_absence():
    p = problem([job(earliest_day=3)], [tech(absent={3})])
    v = only_visit(solve(p, 1))
    assert v.day >= 4


def test_unschedulable_job_is_reported():
    p = problem([job(skill="refrigeration")])
    plan = solve(p, 1)
    assert plan.visits == [] and plan.unscheduled == ["J1"]


def test_higher_priority_goes_first_with_limited_capacity():
    long = dict(duration=7 * 60, pattern="continuous")
    jobs = [
        job("LOW", priority_chf=1_000, waiting_cost_per_min=0.5, **long),
        job("HIGH", priority_chf=100_000, waiting_cost_per_min=20.0, **long),
    ]
    plan = solve(problem(jobs), 1)
    days = {v.job_key: v.day for v in plan.visits}
    assert days["HIGH"] == 0
    assert days.get("LOW", 99) > 0


def test_scores_count_travel_and_production():
    p = problem([job(pattern="continuous")])
    s = score_plan(p, naive_plan(p))
    assert s.travel_km > 2 * 90  # Hamburg <-> Bremen and back, road distance
    assert s.production_stop_h == pytest.approx(1.0)
    assert s.production_loss == pytest.approx(1000 / 60 * 60)


@pytest.fixture
def pipeline(session, tmp_path):
    run_fleet(session, datetime(2026, 12, 7), history_days=200, lookahead_days=45,
              out_dir=tmp_path)  # fmt: skip
    data = load_run_data(session)
    assess_fleet(session, "ml", data)
    return data


def test_build_solve_store(session, pipeline):
    p = build_problem(session, datetime(2026, 12, 7), 6, p30_threshold=0.3)
    assert p.jobs, "expected at-risk machines"
    assert all(j.duration > 0 for j in p.jobs)
    assert [j.priority_chf for j in p.jobs] == sorted((j.priority_chf for j in p.jobs),
                                                      reverse=True)  # fmt: skip
    plan = solve(p, 1)
    rows = store_plan(session, p, plan)
    assert len(rows) == len(p.jobs)
    scheduled = session.scalars(
        select(MaintenanceJob).where(MaintenanceJob.status == JobStatus.SCHEDULED)
    ).all()
    assert len(scheduled) == len(plan.visits)
    assert all(j.technician_id and j.scheduled_start for j in scheduled)
    # predictive jobs get their parts reserved
    predictive = [j for j in p.jobs if j.parts]
    if predictive:
        assert session.scalars(select(JobPart)).first() is not None
    # storing again replaces open jobs instead of duplicating them
    store_plan(session, p, plan)
    assert len(session.scalars(select(MaintenanceJob)).all()) == len(p.jobs)


def test_part_shortage_delays_job(session, pipeline):
    for part in session.scalars(select(Part)):
        part.stock_qty = 0
    session.flush()
    p = build_problem(session, datetime(2026, 12, 7), 6, p30_threshold=0.3)
    with_parts = [j for j in p.jobs if j.parts]
    assert with_parts and all(j.shortages and j.earliest_day >= 3 for j in with_parts)


def test_benchmark_one_week(session, pipeline):
    results = run_benchmark(session, pipeline, weeks=1, time_limit_s=1)
    assert len(results) == 1
    assert set(results[0].scores) == {"optimized", "naive"}
    assert "Total expected cost" in benchmark_markdown(results)
    assert isinstance(results[0].monday, pd.Timestamp)


def test_waiting_cost_follows_the_breakdown_risk():
    def chance(p7, rul):
        return 7 * breakdown_chance_per_day(AssessmentInput(1, p7, 0.9, "X", rul, False))

    assert chance(0.02, 20.0) == pytest.approx(0.02)  # can wait for an idle window
    assert chance(0.60, 20.0) == pytest.approx(0.60)
    assert chance(0.02, 3.0) == pytest.approx(0.45)  # short remaining life: not safe to wait
    assert chance(0.02, None) == pytest.approx(0.02)


def test_operating_share():
    assert operating_share(USAGE_PATTERNS["continuous"]) == pytest.approx(1.0)
    assert operating_share(USAGE_PATTERNS["one_shift"]) == pytest.approx(40 / 168)


def test_long_repair_is_not_skipped_to_save_the_production_stop():
    """The stop is only postponed by skipping, so a likely fault is repaired this week."""
    j = job(pattern="continuous", duration=480, loc=HAMBURG, priority_chf=4_000,
            production_loss_per_min=10.0, waiting_cost_per_min=0.01)  # fmt: skip
    assert not solve(problem([j]), 1).unscheduled


def test_no_new_job_after_the_repair(session, pipeline):
    p = build_problem(session, datetime(2026, 12, 7), 6, p30_threshold=0.3)
    store_plan(session, p, solve(p, 1))
    row = session.scalars(select(MaintenanceJob)).first()
    row.status, row.completed_at = JobStatus.DONE, row.scheduled_end or datetime(2026, 12, 8)
    session.flush()
    again = build_problem(session, datetime(2026, 12, 7), 6, p30_threshold=0.3)
    assert row.machine_id not in {j.machine_id for j in again.jobs}
    assert len(again.jobs) == len(p.jobs) - 1
