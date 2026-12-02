"""Load a simulation run's data for analysis."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.db.models import CompressorType, Machine, SimulationRun
from apm.pipeline import MachineInfo, daily_features


@dataclass
class RunData:
    run: SimulationRun
    machines: list[MachineInfo]
    features: pd.DataFrame
    # Ground-truth failures (incl. look-ahead). Analyzers only see the part before
    # their training cut-off, via build_labels(known_until=...).
    events: pd.DataFrame


def latest_run(session: Session) -> SimulationRun:
    run = session.scalars(select(SimulationRun).order_by(SimulationRun.id.desc())).first()
    if run is None:
        raise SystemExit("No simulation run found. Run `apm simulate` first.")
    return run


def machine_infos(session: Session) -> list[MachineInfo]:
    return [
        MachineInfo(
            machine_id=m.id,
            service_interval_h=m.model.service_interval_h,
            oil_free=m.model.compressor_type == CompressorType.OIL_FREE_SCREW,
            has_dryer=m.model.has_integrated_dryer,
        )
        for m in session.scalars(select(Machine).order_by(Machine.id))
    ]


def events_frame(run: SimulationRun) -> pd.DataFrame:
    return pd.DataFrame(
        [
            dict(machine_id=f.machine_id, failure_mode=f.failure_mode.code, onset=f.onset,
                 failure=f.failure, restored=f.restored)
            for f in run.failures
        ],
        columns=["machine_id", "failure_mode", "onset", "failure", "restored"],
    )  # fmt: skip


def load_run_data(session: Session, run: SimulationRun | None = None) -> RunData:
    run = run or latest_run(session)
    machines = machine_infos(session)
    telemetry = pd.read_parquet(run.telemetry_path)
    features = daily_features(telemetry, machines)
    return RunData(run=run, machines=machines, features=features, events=events_frame(run))
