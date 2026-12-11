"""TimeNet export and OpenTSLM samples."""

import json
from collections import Counter

import numpy as np
import pandas as pd
import pytest

from apm.analysis.data import latest_run
from apm.db import session_scope
from apm.tslm import opentslm as ot
from apm.tslm import windows as win

pytest.importorskip("timenet")
from timenet.reader import TimeFReader  # noqa: E402

from apm.tslm import export  # noqa: E402

NOW = pd.Timestamp("2026-12-07")


def test_windows_label_only_clear_cases():
    rows = [
        (1, "BEARING_WEAR", "2026-11-20", "2026-12-10", "2026-12-11"),  # developing now
        (2, "BEARING_WEAR", "2026-11-20", "2027-01-20", "2027-01-21"),  # fails in > 30 days
        (3, "BEARING_WEAR", "2026-12-08", "2026-12-20", "2026-12-21"),  # starts tomorrow
        (4, "BEARING_WEAR", "2026-11-01", "2026-12-06", "2026-12-08"),  # standing still now
    ]
    events = pd.DataFrame(
        rows, columns=["machine_id", "failure_mode", "onset", "failure", "restored"]
    )
    for col in ("onset", "failure", "restored"):
        events[col] = pd.to_datetime(events[col])
    made = win.make_windows(
        events, list(range(1, 11)), NOW - pd.Timedelta(days=200), NOW, healthy_ratio=1000
    )
    at_now = {w.machine_id: w for w in made if w.end == NOW}
    assert at_now[1].labels == ("BEARING_WEAR",) and at_now[1].days_to_failure == 3
    healthy = [w for w in made if w.labels == ("NONE",)]
    assert healthy and all(w.days_to_failure is None for w in healthy)
    assert not {2, 3, 4} & set(at_now)
    assert all(w.end <= NOW and w.end - w.start == pd.Timedelta(days=28) for w in made)


def test_split_keeps_rare_faults_in_training():
    counts = {m: Counter({"NONE": 10}) for m in range(1, 21)}
    counts[7]["MOTOR_OVERHEAT"] = 1  # on one machine only
    split = win.split_machines(counts)
    assert split[7] == "train"
    assert Counter(split.values()) == {"train": 14, "validation": 3, "test": 3}
    assert split == win.split_machines(counts)  # reproducible


@pytest.fixture(scope="module")
def exported(pipeline_db, tmp_path_factory):
    from apm.db import get_engine

    root = tmp_path_factory.mktemp("timenet")
    engine = get_engine(f"sqlite:///{pipeline_db}")
    with session_scope(engine) as session:
        path = export.write_dataset(export.build_dataset(session), root)
        telemetry = pd.read_parquet(latest_run(session).telemetry_path)
    engine.dispose()
    with TimeFReader.open(path) as reader:
        yield path, reader.read(), telemetry


def test_stored_values_match_the_telemetry(exported):
    _, dataset, tel = exported
    for record in dataset.records[:: max(1, len(dataset.records) // 5)]:
        m = record.metadata
        rows = tel[
            (tel["machine_id"] == m["machine_id"])
            & (tel["ts"] >= m["window_start"])
            & (tel["ts"] < m["window_end"])
        ]
        for s in record.signals:
            stored = s.to_arrow().to_numpy(zero_copy_only=False).astype("float32")
            np.testing.assert_array_equal(
                stored, rows[s.metadata["column"]].to_numpy("float32"), s.name
            )


def test_no_machine_in_two_splits(exported):
    _, dataset, _ = exported
    seen = {}
    for task in dataset.tasks:
        seen.setdefault(task.inputs[0].metadata["machine_id"], set()).add(task.split)
    assert all(len(splits) == 1 for splits in seen.values())
    assert {s for splits in seen.values() for s in splits} == {"train", "validation", "test"}


def test_tasks_do_not_reveal_the_truth(exported):
    _, dataset, _ = exported
    assert any(a.key == "fault developing" for r in dataset.records for a in r.annotations)
    for task in dataset.tasks:
        assert {a.key for a in task.input_annotations} == {"compressor type", "rated power"}


def test_export_again_replaces_the_old_one(exported, pipeline_engine):
    path, dataset, _ = exported
    with session_scope(pipeline_engine) as session:
        again = export.write_dataset(export.build_dataset(session), path.parents[2])
    assert again == path and [p.name for p in path.parent.iterdir()] == ["1.0.0"]


def test_opentslm_samples(exported, tmp_path):
    _, dataset, _ = exported
    stats = ot.write_samples(dataset, tmp_path)
    assert sum(s.windows for s in stats.values()) == len(dataset.records)
    for split in stats:
        for line in (tmp_path / f"{split}.jsonl").read_text().splitlines():
            s = json.loads(line)
            series = np.array(s["time_series"])  # fails if lengths differ
            # What OpenTSLM's TextTimeSeriesPrompt requires: numbers only, one text each.
            assert series.ndim == 2 and np.isfinite(series).all()
            assert len(series) == len(s["time_series_text"])
            assert ot.parse_answer(s["answer"]) == tuple(sorted(s["label"]))
            asked = s["pre_prompt"] + " ".join(s["time_series_text"])
            assert not any(ot.ANSWERS[c] in asked for c in s["label"])


def test_fill_gaps():
    nan = np.nan
    assert ot.fill_gaps(np.array([nan, 1, nan, nan, 4, nan])).tolist() == [1, 1, 1, 1, 4, 4]
    assert ot.fill_gaps(np.array([nan, nan])) is None


@pytest.mark.parametrize(
    "text, codes",
    [
        ("The pressure drop rises. Answer: Oil separator clogged", ("OIL_SEPARATOR_CLOG",)),
        (
            "Answer: cooler fouling; Airend bearing wear.<|end_of_text|>",
            ("BEARING_WEAR", "COOLER_FOULING"),
        ),
        ("Answer: No fault", ("NONE",)),
        ("Answer: No fault; Cooler fouling", None),  # contradicts itself
        ("Answer: Something else", None),
        ("It looks healthy.", None),
    ],
)
def test_parse_answer(text, codes):
    assert ot.parse_answer(text) == codes


def test_model_is_not_connected_yet():
    with pytest.raises(NotImplementedError, match="docs/timenet.md"):
        ot.load_model("OpenTSLM/anything")
