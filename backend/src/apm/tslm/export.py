"""Build the TimeNet dataset: one record per window, with tasks, splits and annotations.

Deliberately left out: customer names, sites and serial numbers (the dataset is meant to be
shared). The true fault is stored as an annotation that no task passes to the model.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pyarrow as pa
from sqlalchemy import select
from sqlalchemy.orm import Session
from timenet.dataset import Record, RegularAxis, Signal, Source, TimeFDataset
from timenet.types import (
    Annotation,
    ClassificationTask,
    DatasetMetadata,
    Label,
    LabelSet,
    MissingReason,
    MissingValues,
    ScalarPredictionTask,
    Split,
    TimeInterval,
    TimeOrigin,
    TimeSeriesSpec,
)

from apm.analysis.data import events_frame, latest_run
from apm.db.models import CompressorType, Machine, SimulationRun
from apm.seed import reference
from apm.tslm.windows import NO_FAULT, WINDOW_DAYS, Window, make_windows

DATASET_ID = "aerocomp/compressor-faults"
DATASET_VERSION = "1.0.0"

# column: (unit for TimeNet, unit in texts)
SIGNALS = {
    "load_ratio": ("dimensionless", "share"),
    "ambient_temp_c": ("degree_Celsius", "°C"),
    "discharge_pressure_bar": ("bar", "bar"),
    "discharge_temp_c": ("degree_Celsius", "°C"),
    "oil_temp_c": ("degree_Celsius", "°C"),
    "motor_current_a": ("ampere", "A"),
    "motor_winding_temp_c": ("degree_Celsius", "°C"),
    "vibration_rms_mm_s": ("millimeter / second", "mm/s"),
    "vibration_bearing_band_g": ("standard_gravity", "g"),
    "air_filter_dp_mbar": ("millibar", "mbar"),
    "separator_dp_bar": ("bar", "bar"),
    "dew_point_c": ("degree_Celsius", "°C"),
}
SENSOR_NAMES = reference.SIGNALS | {"load_ratio": "Load"}
NO_READINGS = MissingValues(
    reason=MissingReason.NOT_RECORDED,
    description="The machine stood still, or (rarely) the sensor dropped out.",
)
FAULTS = LabelSet(
    name="compressor_fault",
    labels=(
        Label(name=NO_FAULT, description="No fault is developing."),
        *(Label(name=m["code"], description=m["description"]) for m in reference.FAILURE_MODES),
    ),
    multi_label=True,
)


def _us(delta: pd.Timedelta) -> int:
    return int(delta / pd.Timedelta(microseconds=1))


@dataclass(frozen=True)
class MachineFacts:
    machine_id: int
    model: str
    power_kw: float
    oil_free: bool
    has_dryer: bool

    @property
    def annotations(self) -> list[Annotation]:
        """What a model may know about the machine."""
        kind = "oil-free screw" if self.oil_free else "oil-injected screw"
        return [
            Annotation(key="compressor type", value=kind),
            Annotation(key="rated power", value=float(self.power_kw), unit="kW"),
        ]

    def fitted(self, column: str) -> bool:
        if column == "separator_dp_bar":
            return not self.oil_free
        return column != "dew_point_c" or self.has_dryer


def machine_facts(session: Session) -> dict[int, MachineFacts]:
    return {
        m.id: MachineFacts(
            m.id,
            m.model.name,
            m.model.power_kw,
            m.model.compressor_type == CompressorType.OIL_FREE_SCREW,
            m.model.has_integrated_dryer,
        )
        for m in session.scalars(select(Machine).order_by(Machine.id))
    }


def build_record(
    w: Window, tel: pd.DataFrame, events: pd.DataFrame, facts: MachineFacts, freq_minutes: int
) -> Record:
    """``tel``: this machine's telemetry, indexed by time."""
    data = tel.loc[w.start : w.end - pd.Timedelta(microseconds=1)]
    expected = WINDOW_DAYS * 24 * 60 // freq_minutes
    if len(data) != expected:
        raise ValueError(f"machine {w.machine_id}, {w.end}: {len(data)} of {expected} rows")
    axis = RegularAxis(period_us=Fraction(freq_minutes * 60_000_000))
    signals = [
        Signal(
            name=SENSOR_NAMES[col],
            spec=TimeSeriesSpec(
                spec_type=col,
                name=SENSOR_NAMES[col],
                unit_value=unit,
                dtype="float32",
                missing=NO_READINGS,
            ),
            time_axis=axis,
            data=pa.array(data[col], type=pa.float32(), from_pandas=True),
            metadata={"column": col, "unit": text_unit},
        )
        for col, (unit, text_unit) in SIGNALS.items()
        if facts.fitted(col)
    ]
    # Ground truth on the timeline (cut to the window).
    notes = facts.annotations
    mine = events[(events["machine_id"] == w.machine_id) & (events["onset"] < w.end)]
    for e in mine[mine["restored"] > w.start].itertuples():
        for key, start, end in (
            ("fault developing", e.onset, e.failure),
            ("breakdown", e.failure, e.restored),
        ):
            start, end = max(start, w.start), min(end, w.end)
            if start < end:
                span = TimeInterval(start_us=_us(start - w.start), end_us=_us(end - w.start))
                notes.append(Annotation(key=key, value=e.failure_mode, span=span))
    return Record(
        sources=(
            Source(name="Compressor", signals=tuple(signals), metadata={"model": facts.model}),
        ),
        annotations=tuple(notes),
        # The simulator has no time zone; its clock is stored as UTC.
        start_time=TimeOrigin(w.start.tz_localize("UTC").to_pydatetime()),
        metadata={
            "machine_id": w.machine_id,
            "window_start": w.start.isoformat(),
            "window_end": w.end.isoformat(),
        },
    )


def build_dataset(session: Session, run: SimulationRun | None = None) -> TimeFDataset:
    run = run or latest_run(session)
    events = events_frame(run)
    facts = machine_facts(session)
    windows = make_windows(
        events, list(facts), pd.Timestamp(run.start), pd.Timestamp(run.reference_date)
    )
    telemetry = {
        int(m): g.set_index("ts").sort_index()
        for m, g in pd.read_parquet(run.telemetry_path).groupby("machine_id")
    }
    dataset = TimeFDataset(
        metadata=DatasetMetadata(
            dataset_id=DATASET_ID,
            dataset_version=DATASET_VERSION,
            name="AeroComp compressor faults (simulated)",
            description=(
                f"Simulated hourly sensor data of {len(facts)} industrial air compressors in "
                f"{WINDOW_DAYS}-day windows. Task: name the faults that are developing at the "
                "end of the window. Not real machines; splits are by machine."
            ),
            license="NONE",
            domains=("industrial",),
            tags=("predictive-maintenance", "compressor", "simulated", f"seed-{run.seed}"),
        )
    )
    n_facts = len(next(iter(facts.values())).annotations)
    for w in windows:
        record = build_record(
            w, telemetry[w.machine_id], events, facts[w.machine_id], run.freq_minutes
        )
        dataset.add_record(record=record)
        common = {
            "inputs": (record,),
            "split": Split(w.split),
            "input_annotations": record.annotations[:n_facts],  # never the ground truth
        }
        dataset.add_task(
            task=ClassificationTask(
                prompt="Which faults are developing at the end of the period?",
                targets=w.labels,
                label_set=FAULTS,
                **common,
            )
        )
        if w.days_to_failure is not None:
            dataset.add_task(
                task=ScalarPredictionTask(
                    prompt="In how many days will the machine break down?",
                    targets=(w.days_to_failure,),
                    unit="day",
                    target_name="days_to_failure",
                    **common,
                )
            )
    return dataset


def write_dataset(dataset: TimeFDataset, root: Path) -> Path:
    """Write the dataset (replacing an older export of the same version), then read it back."""
    from timenet.reader import TimeFReader
    from timenet.writer import TimeFWriter

    dataset.derive_schema()
    with TimeFWriter(root, dataset, values_backend="parquet", replace=True) as writer:
        writer.write()
    path = root / DATASET_ID / DATASET_VERSION
    with TimeFReader.open(path) as reader:
        stored = reader.read()
    if (len(stored.records), len(stored.tasks)) != (len(dataset.records), len(dataset.tasks)):
        raise RuntimeError(f"{path} is incomplete")
    return path
