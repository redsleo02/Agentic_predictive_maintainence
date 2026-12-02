from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import select

from apm.db.models import FailureMode, Machine, SimulatedFailure
from apm.seed.fleet import USAGE_PATTERNS
from apm.simulator import (
    PROFILES,
    SIGNAL_COLUMNS,
    FailureEvent,
    MachineSpec,
    run_fleet,
    sample_events,
    schedule_mask,
    simulate_machine,
)

START = datetime(2026, 9, 7)  # a Monday


def make_spec(**overrides) -> MachineSpec:
    base = dict(
        machine_id=1, model_code="AC-S45", oil_free=False, power_kw=45, has_dryer=True,
        variable_speed=False, service_interval_h=4000, usage_pattern="continuous",
        weekly_hours=USAGE_PATTERNS["continuous"], install_date=date(2022, 1, 1),
        sla_response_hours=24, failure_modes=tuple(PROFILES),
        repair_hours={"BEARING_WEAR": 8}, running_hours_at_start=10_000,
    )  # fmt: skip
    return MachineSpec(**{**base, **overrides})


def hourly(days: int) -> pd.DatetimeIndex:
    return pd.date_range(START, START + timedelta(days=days), freq="1h", inclusive="left")


def test_schedule_mask_one_shift():
    idx = pd.DatetimeIndex(
        [
            datetime(2026, 9, 7, 7),  # Monday 07:00 -> on
            datetime(2026, 9, 7, 15),  # Monday 15:00 -> off
            datetime(2026, 9, 12, 7),  # Saturday -> off
            datetime(2026, 12, 28, 7),  # Monday in Christmas shutdown -> off
        ]
    )
    mask = schedule_mask(idx, USAGE_PATTERNS["one_shift"], "one_shift")
    assert mask.tolist() == [True, False, False, False]
    assert schedule_mask(idx, USAGE_PATTERNS["continuous"], "continuous").all()


def test_profiles_match_failure_mode_reference(session):
    for fm in session.scalars(select(FailureMode)):
        profile = PROFILES[fm.code]
        assert {e.signal for e in profile.effects} == set(fm.affected_signals), fm.code


def test_healthy_machine_in_normal_ranges():
    df = simulate_machine(make_spec(), hourly(14), [], np.random.default_rng(0), glitches=False)
    assert list(df.columns) == ["ts", "machine_id", *SIGNAL_COLUMNS]
    assert df.running.all()
    assert df.discharge_temp_c.between(60, 110).all()
    assert df.vibration_bearing_band_g.max() < 0.1
    assert df.dew_point_c.between(-2, 8).all()
    assert df.running_hours.iloc[-1] == pytest.approx(10_000 + 14 * 24)


def test_stopped_machine_reports_nan():
    spec = make_spec(usage_pattern="one_shift", weekly_hours=USAGE_PATTERNS["one_shift"])
    df = simulate_machine(spec, hourly(7), [], np.random.default_rng(0))
    off = df[df.running == 0]
    assert len(off) > 0
    assert off.discharge_temp_c.isna().all()
    assert off.ambient_temp_c.notna().all()
    assert (off.load_ratio == 0).all()


def bearing_event(**kw) -> FailureEvent:
    return FailureEvent(
        machine_id=1,
        failure_mode="BEARING_WEAR",
        onset=START + timedelta(days=2),
        failure=START + timedelta(days=30),
        restored=START + timedelta(days=32),
        **kw,
    )


def test_run_to_failure_degrades_then_breaks_down():
    idx = hourly(40)
    df = simulate_machine(make_spec(), idx, [bearing_event()], np.random.default_rng(1)).set_index(
        "ts"
    )
    healthy = df.loc[: START + timedelta(days=1), "vibration_bearing_band_g"].mean()
    late = df.loc[START + timedelta(days=28) : START + timedelta(days=30, hours=-1)]
    assert late.vibration_bearing_band_g.mean() > healthy + 0.5
    down = df.loc[START + timedelta(days=30) : START + timedelta(days=32, hours=-1)]
    assert (down.running == 0).all()
    after = df.loc[START + timedelta(days=33) :]
    assert after.running.all()
    assert after.vibration_bearing_band_g.mean() == pytest.approx(healthy, abs=0.01)


def test_preventive_repair_avoids_breakdown():
    event = bearing_event(
        repair_start=START + timedelta(days=20), repair_end=START + timedelta(days=20, hours=8)
    )
    assert event.prevented
    df = simulate_machine(
        make_spec(), hourly(40), [event], np.random.default_rng(1), glitches=False
    )
    assert (df.running == 0).sum() == 8  # only the repair itself
    after = df[df.ts >= START + timedelta(days=21)]
    assert after.vibration_bearing_band_g.max() < 0.1


def test_glitches_add_spikes_and_dropouts():
    clean = simulate_machine(make_spec(), hourly(60), [], np.random.default_rng(2), glitches=False)
    messy = simulate_machine(make_spec(), hourly(60), [], np.random.default_rng(2))
    assert clean.discharge_temp_c.notna().all()
    assert 0 < messy.discharge_temp_c.isna().mean() < 0.02
    assert messy.discharge_temp_c.max() > clean.discharge_temp_c.max() + 10


def test_sample_events_respects_window_and_no_overlap():
    spec = make_spec()
    start, end = datetime(2026, 1, 1), datetime(2027, 1, 1)
    events = sample_events(spec, start, end, 8760, np.random.default_rng(3))
    assert events, "a 24/7 machine should fail at least once a year"
    for e in events:
        assert start <= e.failure < end
        assert e.onset < e.failure < e.restored
        assert e.failure_mode in spec.failure_modes
        assert 0.6 <= e.severity <= 1.3
    for code in spec.failure_modes:
        same = [e for e in events if e.failure_mode == code]
        for a, b in zip(same, same[1:], strict=False):
            assert b.onset >= a.restored


def test_more_running_hours_means_more_failures():
    spec = make_spec()
    rng = np.random.default_rng(5)
    start, end = datetime(2026, 1, 1), datetime(2027, 1, 1)
    low = sum(len(sample_events(spec, start, end, 2000, rng)) for _ in range(200))
    high = sum(len(sample_events(spec, start, end, 8000, rng)) for _ in range(200))
    assert high > 3 * low


def test_run_fleet_writes_telemetry_and_ground_truth(session, tmp_path):
    ref = datetime(2026, 12, 7)
    result = run_fleet(session, ref, history_days=30, lookahead_days=30, out_dir=tmp_path)
    tel = pd.read_parquet(result.run.telemetry_path)
    assert tel.machine_id.nunique() == 50
    assert len(tel) == 50 * 30 * 24
    assert tel.ts.max() < ref

    stored = session.scalars(select(SimulatedFailure)).all()
    assert len(stored) == len(result.events)
    assert all(e.failure < result.run.lookahead_end for e in stored)

    # Running hours at the end of history match the machine master data (approximately,
    # downtime from failures makes the simulated value a bit lower).
    last = tel.sort_values("ts").groupby("machine_id").running_hours.last()
    for m in session.scalars(select(Machine)):
        assert last[m.id] <= m.running_hours + 1
        assert last[m.id] >= m.running_hours - 30 * 24


def test_run_fleet_is_deterministic(session, tmp_path):
    ref = datetime(2026, 12, 7)
    a = run_fleet(session, ref, history_days=7, lookahead_days=7, out_dir=tmp_path / "a")
    b = run_fleet(session, ref, history_days=7, lookahead_days=7, out_dir=tmp_path / "b")
    pd.testing.assert_frame_equal(a.telemetry, b.telemetry)
