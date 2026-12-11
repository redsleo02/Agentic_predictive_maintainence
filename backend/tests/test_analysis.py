from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select

from apm.analysis import (
    MLAnalyzer,
    RuleBasedAnalyzer,
    assess_fleet,
    evaluate_analyzer,
    load_run_data,
)
from apm.analysis.evaluate import report_markdown
from apm.db.models import HealthAssessment
from apm.pipeline import MachineInfo, build_labels, feature_columns, machine_daily_features
from apm.simulator import FailureEvent, run_fleet, simulate_machine
from tests.test_simulator import make_spec

START = datetime(2026, 1, 5)
INFO = MachineInfo(machine_id=1, service_interval_h=4000, oil_free=False, has_dryer=True)


def telemetry(days: int, events: list[FailureEvent], seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range(START, START + timedelta(days=days), freq="1h", inclusive="left")
    return simulate_machine(make_spec(), idx, events, np.random.default_rng(seed))


def test_adaptive_baseline_stays_centred_over_the_seasons():
    feats = machine_daily_features(telemetry(365, []), INFO)
    monthly = feats.groupby(feats.date.dt.month)[["z_discharge_temp_c", "z_oil_temp_c"]].median()
    assert monthly.abs().max().max() < 1.0


def bearing(onset_day: int, failure_day: int) -> FailureEvent:
    return FailureEvent(
        machine_id=1,
        failure_mode="BEARING_WEAR",
        onset=START + timedelta(days=onset_day),
        failure=START + timedelta(days=failure_day),
        restored=START + timedelta(days=failure_day + 2),
    )


def test_degradation_raises_z_and_no_carry_over_after_breakdown():
    feats = machine_daily_features(telemetry(150, [bearing(90, 120)]), INFO).set_index("date")
    day = lambda d: START + timedelta(days=d)  # noqa: E731
    assert feats.loc[day(80), "z_vibration_bearing_band_g"] < 2
    assert feats.loc[day(118), "z_vibration_bearing_band_g"] > 10
    assert feats.loc[day(118), "slope_vibration_bearing_band_g"] > 0
    assert feats.loc[day(120), "down_now"]
    # After the repair the values come from fresh readings, not the pre-failure state.
    assert feats.loc[day(123), "z_vibration_bearing_band_g"] < 3
    assert set(feature_columns()) <= set(feats.columns)


def test_labels():
    days = pd.DataFrame({"machine_id": 1, "date": pd.date_range(START, periods=40, freq="D")})
    events = pd.DataFrame([vars(bearing(10, 30))])[
        ["machine_id", "failure_mode", "onset", "failure", "restored"]
    ]
    lab = build_labels(days, events, known_until=START + timedelta(days=100)).set_index("date")
    d = lambda n: START + timedelta(days=n)  # noqa: E731
    assert lab.loc[d(5), "failure_mode"] == "NONE"  # before onset
    assert lab.loc[d(5), "fail_30d"] == 1 and lab.loc[d(5), "fail_7d"] == 0
    assert lab.loc[d(20), "failure_mode"] == "BEARING_WEAR"
    assert lab.loc[d(20), "rul_days"] == pytest.approx(9)
    assert lab.loc[d(25), "fail_7d"] == 1
    assert lab.loc[d(30), "down"]
    assert np.isnan(lab.loc[d(35), "rul_days"])

    # A failure that happens after the training cut-off must stay invisible.
    hidden = build_labels(days, events, known_until=d(25))
    assert hidden["fail_30d"].sum() == 0
    assert not hidden["label_known_30d"].iloc[-1]


def test_rule_based_analyzer():
    cols = feature_columns()
    feats = pd.DataFrame([dict.fromkeys(cols, 0.0), dict.fromkeys(cols, 0.0)])
    feats["pressure_instability"] = 1.0
    feats.loc[1, "z_vibration_bearing_band_g"] = 12.0
    feats.loc[1, "z_vibration_rms_mm_s"] = 8.0
    feats.loc[1, "slope_vibration_bearing_band_g"] = 1.0
    pred = RuleBasedAnalyzer().predict(feats)
    assert pred.loc[0, "failure_mode"] == "NONE" and pred.loc[0, "health_score"] > 95
    assert pred.loc[1, "failure_mode"] == "BEARING_WEAR"
    assert pred.loc[1, "p_fail_30d"] > 0.9
    assert "bearing" in pred.loc[1, "explanation"].lower()


@pytest.fixture
def simulated(session, tmp_path):
    run_fleet(session, datetime(2026, 12, 7), history_days=240, lookahead_days=45,
              out_dir=tmp_path)  # fmt: skip
    return load_run_data(session)


def test_backtest_ml_beats_chance(simulated):
    run = simulated.run
    split = pd.Timestamp(run.start) + pd.Timedelta(days=150)
    ref, end = pd.Timestamp(run.reference_date), pd.Timestamp(run.lookahead_end)
    results = [
        evaluate_analyzer(a, simulated.features, simulated.events, split, ref, end)
        for a in (RuleBasedAnalyzer(), MLAnalyzer())
    ]
    rules, ml = results
    assert ml.day_metrics[30]["roc_auc"] > 0.7
    assert ml.detection_rate > 0.6
    assert rules.detection_rate > 0.6
    report = report_markdown(results, split, ref, 1000)
    assert "ml-hgb-v1" in report and "rules-v1" in report


def test_assess_fleet_stores_assessments(session, simulated):
    result = assess_fleet(session, "ml", simulated)
    assert len(result) == 50
    assert session.scalar(select(func.count(HealthAssessment.id))) == 50
    assert result["health_score"].between(0, 100).all()
    assert (result.loc[result.down_now, "failure_mode"] == "DOWN").all()
    assert result["explanation"].notna().all()


def test_past_fault_does_not_become_the_normal_state():
    """A breakdown inside the baseline window must not distort the readings after it."""
    tel = telemetry(260, [bearing(90, 150)])
    z = machine_daily_features(tel, INFO).set_index("date")["z_vibration_bearing_band_g"]
    start = tel["ts"].min().normalize()
    after = z[start + pd.Timedelta(days=200) : start + pd.Timedelta(days=255)]
    assert after.abs().median() < 1.0
    # The fault itself still stands out.
    assert z[start + pd.Timedelta(days=140) : start + pd.Timedelta(days=148)].median() > 3


def test_features_never_use_the_future():
    """Cutting the data off (even before a later breakdown) must not change earlier days."""
    tel = telemetry(260, [bearing(90, 150), bearing(170, 210)])
    cut = tel["ts"].min().normalize() + pd.Timedelta(days=200)
    full = machine_daily_features(tel, INFO)
    past = machine_daily_features(tel[tel["ts"] < cut], INFO)
    pd.testing.assert_frame_equal(
        past.reset_index(drop=True), full[full["date"] < cut].reset_index(drop=True)
    )
