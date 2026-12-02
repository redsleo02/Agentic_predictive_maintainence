from datetime import datetime, timedelta

import pandas as pd
import pytest

from apm.analysis import load_run_data
from apm.db import session_scope
from apm.evaluation import (
    FleetSim,
    account,
    evaluate_strategies,
    strategy_chart,
    strategy_markdown,
)
from apm.evaluation.closed_loop import PlannedVisit
from apm.simulator import FailureEvent


@pytest.fixture
def sim(pipeline_engine):
    with session_scope(pipeline_engine) as s:
        data = load_run_data(s)
        yield s, data, FleetSim(s, data)
        s.rollback()


def test_resimulation_reproduces_stored_telemetry(sim):
    _, data, fs = sim
    stored = pd.read_parquet(data.run.telemetry_path)
    for mid in (1, 25):
        a = fs.telemetry(mid, fs.events[mid], []).reset_index(drop=True)
        b = stored[stored.machine_id == mid].reset_index(drop=True)
        pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_account_breakdown_vs_prevented(sim):
    _, _, fs = sim
    mid = next(iter(fs.machines))
    w0, w1 = datetime(2026, 11, 2), datetime(2026, 11, 30)
    fail = datetime(2026, 11, 10, 10)
    event = FailureEvent(mid, "AIR_FILTER_CLOG", fail - timedelta(days=20), fail,
                         fail + timedelta(hours=30))  # fmt: skip
    events = {m: [] for m in fs.machines}
    events[mid] = [event]
    broken = account("x", fs, events, [], [], w0, w1)
    assert broken.breakdowns == 1 and broken.prevented == 0
    assert broken.costs["emergency_callouts"] > 0 and broken.total_cost > 0
    assert sum(broken.weekly_cost) == pytest.approx(broken.total_cost)

    fixed = FailureEvent(**{**event.__dict__, "repair_start": fail - timedelta(days=3),
                            "repair_end": fail - timedelta(days=3, hours=-1)})  # fmt: skip
    events[mid] = [fixed]
    visit = PlannedVisit(mid, fixed.repair_start, fixed.repair_end, True, 76.0, 40.0)
    prevented = account("y", fs, events, [visit], [], w0, w1)
    assert prevented.breakdowns == 0 and prevented.prevented == 1
    assert prevented.unplanned_downtime_h == 0
    assert prevented.total_cost < broken.total_cost


def test_strategies_face_the_same_failures(sim, tmp_path):
    s, data, _ = sim
    results = evaluate_strategies(s, data, weeks=3, time_limit_s=1)
    assert [r.name for r in results] == ["reactive", "preventive", "predictive"]
    reactive = results[0]
    assert reactive.visits == 0 and reactive.prevented == 0
    totals = {r.breakdowns + r.prevented for r in results}
    assert len(totals) == 1  # same failure events in the window for every strategy
    for r in results:
        assert 0 <= r.availability <= 1
        assert r.visits_wrong_diagnosis <= r.visits_without_finding <= r.visits
    md = strategy_markdown(results)
    assert "Predictive (this system)" in md and "Availability" in md
    assert strategy_chart(results, tmp_path / "chart.png")
    assert (tmp_path / "chart.png").stat().st_size > 1000
