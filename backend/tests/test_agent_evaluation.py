"""Back-test of the diagnosis agent: cases, no leaks, scoring."""

import json

import pandas as pd
import pytest

from apm.agents import evaluation as ev
from apm.analysis.data import load_run_data
from apm.db import session_scope
from tests.test_agents import FakeClient, reply, text, tool

T = pd.Timestamp("2026-11-02")


def events(*rows):
    return pd.DataFrame(rows, columns=["machine_id", "failure_mode", "onset", "failure"]).assign(
        onset=lambda d: pd.to_datetime(d["onset"]), failure=lambda d: pd.to_datetime(d["failure"])
    )


@pytest.mark.parametrize(
    "onset, failure, kind",
    [
        ("2026-10-20", "2026-11-10", "fault"),
        ("2026-10-20", "2026-12-20", "early"),  # degrading, but fails later than 30 days
        ("2026-11-05", "2026-11-20", "unseen"),  # not started yet
        ("2026-12-05", "2026-12-20", "none"),
        ("2026-09-01", "2026-10-01", "none"),  # already repaired
    ],
)
def test_truth(onset, failure, kind):
    assert ev.truth_at(events((1, "BEARING_WEAR", onset, failure)), 1, T)["kind"] == kind


def test_truth_accepts_every_ongoing_fault():
    t = ev.truth_at(
        events(
            (1, "OIL_DEGRADATION", "2026-10-25", "2026-11-25"),
            (1, "COOLER_FOULING", "2026-10-20", "2026-11-10"),
        ),
        1,
        T,
    )
    assert t["modes"] == ["COOLER_FOULING", "OIL_DEGRADATION"] and t["days"] == 8


def make(group, alarm, i, p30=0.6, modes=()):
    return ev.Case(f"c{i}", group, i, "2026-11-02", alarm, 0.1, p30, "BEARING_WEAR", 10.0, 50.0,
                   "x", list(modes), 5.0 if modes else None)  # fmt: skip


def test_scoring():
    bw = ["BEARING_WEAR"]
    cases = [
        make("fault", True, 0, 0.9, bw),
        make("fault", True, 1, 0.52, bw),
        make("false_alarm", True, 2),
        make("false_alarm", True, 3),
        make("fault", False, 4, 0.1, bw),
        make("healthy", False, 5, 0.0),
    ]
    answers = {
        "c0": ev.Answer("c0", "BEARING_WEAR", "high"),
        "c1": ev.Answer("c1", "NONE", "low"),  # real fault dismissed
        "c2": ev.Answer("c2", "NONE", "high"),
        "c3": ev.Answer("c3", "UNCLEAR", "low"),  # in doubt: alarm stays
        "c4": ev.Answer("c4", "BEARING_WEAR", "low"),
        "c5": ev.Answer("c5", None, error="boom"),  # a failed run never dismisses
    }
    r = ev.score(cases, answers)
    assert (r["real_alarms"], r["real_alarms_kept"], r["mode_right_agent"]) == (2, 1, 1)
    assert (r["false_alarms"], r["false_alarms_dismissed"]) == (2, 1)
    assert (r["missed_by_model"], r["missed_found_by_agent"]) == (1, 1)
    assert (r["healthy_confirmed"], r["errors"]) == (0, 1)
    assert r["thresholds"]["0.55"] == {"real_alarms_kept": 1, "false_alarms_dismissed": 0}
    assert r["confidence"]["low"] == {"cases": 3, "right": 1}
    assert "| False alarms | 2 | 1 |" in ev.report_markdown(cases, answers, "m")
    lo, hi = ev.wilson(0, 10)
    assert lo == 0 and 0.2 < hi < 0.35


def test_agent_sees_only_the_past(pipeline_engine, tmp_path):
    with session_scope(pipeline_engine) as s:
        data = load_run_data(s)
        ref = pd.Timestamp(data.run.reference_date)
        as_of = ref - pd.Timedelta(days=28)
        mid = data.machines[0].machine_id
        case = make("fault", True, mid, modes=["BEARING_WEAR"])
        case.as_of = f"{as_of:%Y-%m-%d}"
        given = ev.case_input(s, data, case)
    assert given.telemetry["ts"].max() < as_of

    diagnosis = dict(machine_id=mid, failure_mode="NONE", agrees_with_model=False,
                     confidence="medium", summary="s", evidence=["e"], recommended_action="r",
                     customer_summary="c")  # fmt: skip
    client = FakeClient(
        None,
        [
            reply(tool("get_machine_details", machine_id=mid)),
            reply(tool("get_sensor_history", machine_id=mid, days=21)),
            reply(tool("get_machine_details", machine_id=mid + 1)),
            reply(tool("save_diagnosis", **diagnosis)),
            reply(text("done")),
        ],
    )
    a = ev.run_case(case, given, client=client)
    assert a.error is None and (a.failure_mode, a.confidence) == ("NONE", "medium")
    history = json.loads(client.tool_results(2)[0]["content"])
    assert history["days"][-1] == f"{as_of - pd.Timedelta(days=1):%Y-%m-%d}"
    assert client.tool_results(3)[0]["is_error"]  # other machines are off limits
    # The agent must not learn the truth or that it is being tested.
    sent = json.dumps([c["messages"] for c in client.calls], default=str).lower()
    assert "true_modes" not in sent and "simulat" not in sent and "false_alarm" not in sent

    path = tmp_path / "r.json"
    ev.save_results(path, [case], {a.case_id: a}, "m")
    assert ev.load_answers(path, "m") == {a.case_id: a} and ev.load_answers(path, "other") == {}
