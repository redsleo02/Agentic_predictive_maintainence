"""Run the simulator for the whole fleet stored in the database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.catalog import applicable_failure_modes
from apm.db.models import (
    CompressorType,
    FailureMode,
    Machine,
    SimulatedFailure,
    SimulationRun,
)
from apm.simulator.machine import (
    FailureEvent,
    MachineSpec,
    sample_events,
    schedule_mask,
    simulate_machine,
)
from apm.simulator.profiles import PROFILES

# (machine id, failure mode, days from "now" to the failure, symptom severity)
ScriptedFault = tuple[int, str, float, float]


@dataclass
class FleetResult:
    run: SimulationRun
    telemetry: pd.DataFrame
    events: list[FailureEvent]


def load_specs(session: Session) -> list[MachineSpec]:
    """Machine specs from the DB. ``running_hours_at_start`` is filled in by the runner."""
    repair_hours = {fm.code: fm.repair_duration_h for fm in session.scalars(select(FailureMode))}
    modes_by_model: dict[int, tuple[str, ...]] = {}
    specs = []
    for m in session.scalars(select(Machine).order_by(Machine.id)):
        if m.model_id not in modes_by_model:
            modes_by_model[m.model_id] = tuple(
                fm.code for fm in applicable_failure_modes(session, m.model)
            )
        specs.append(MachineSpec(
            machine_id=m.id,
            model_code=m.model.code,
            oil_free=m.model.compressor_type == CompressorType.OIL_FREE_SCREW,
            power_kw=m.model.power_kw,
            has_dryer=m.model.has_integrated_dryer,
            variable_speed=m.model.variable_speed,
            service_interval_h=m.model.service_interval_h,
            usage_pattern=m.usage_schedule.pattern,
            weekly_hours=m.usage_schedule.weekly_hours,
            install_date=m.install_date,
            sla_response_hours=m.site.customer.sla_response_hours,
            failure_modes=modes_by_model[m.model_id],
            repair_hours=repair_hours,
            running_hours_at_start=m.running_hours,  # value at reference date for now
        ))  # fmt: skip
    return specs


def run_fleet(
    session: Session,
    reference_date: datetime,
    history_days: int = 365,
    lookahead_days: int = 60,
    freq_minutes: int = 60,
    seed: int = 42,
    out_dir: Path | str = "data",
    scripted_faults: list[ScriptedFault] | None = None,
) -> FleetResult:
    """Simulate telemetry for [reference_date - history_days, reference_date).

    Failure events are drawn up to ``reference_date + lookahead_days`` so that the
    fleet contains machines that are degrading "now" and will fail in the future.
    Telemetry is written to Parquet; ground-truth events go to ``simulated_failure``.

    ``scripted_faults`` add developing faults at "now" on top of the random ones (the demo
    week, see ``apm.seed.fleet.DEMO_WEEK_FAULTS``); random events they overlap are dropped.
    """
    scripted: dict[int, list[ScriptedFault]] = {}
    for fault in scripted_faults or []:
        scripted.setdefault(fault[0], []).append(fault)
    start = reference_date - timedelta(days=history_days)
    lookahead_end = reference_date + timedelta(days=lookahead_days)
    freq = f"{freq_minutes}min"
    index = pd.date_range(start, reference_date, freq=freq, inclusive="left")
    full_index = pd.date_range(start, lookahead_end, freq=freq, inclusive="left")
    step_h = freq_minutes / 60

    frames: list[pd.DataFrame] = []
    all_events: list[FailureEvent] = []
    for spec in load_specs(session):
        rng = np.random.default_rng([seed, spec.machine_id])
        sched_full = schedule_mask(full_index, spec.weekly_hours, spec.usage_pattern)
        events = sample_events(spec, start, lookahead_end, sched_full.sum() * step_h, rng)
        if spec.machine_id in scripted:
            events = _add_scripted(spec, events, scripted[spec.machine_id], reference_date)

        # Running hours in the DB refer to the reference date; back-calculate the start.
        sched_hist = sched_full[: len(index)]
        rh_start = max(0.0, spec.running_hours_at_start - sched_hist.sum() * step_h)
        spec = MachineSpec(**{**spec.__dict__, "running_hours_at_start": rh_start})

        frames.append(simulate_machine(spec, index, events, rng))
        all_events.extend(events)

    telemetry = pd.concat(frames, ignore_index=True)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = reference_date.strftime("%Y%m%d")
    path = out / f"telemetry_{stamp}_seed{seed}.parquet"
    telemetry.to_parquet(path, index=False)

    mode_ids = {fm.code: fm.id for fm in session.scalars(select(FailureMode))}
    run = SimulationRun(
        created_at=datetime.now(UTC).replace(tzinfo=None),
        start=start,
        reference_date=reference_date,
        lookahead_end=lookahead_end,
        freq_minutes=freq_minutes,
        seed=seed,
        telemetry_path=str(path),
        failures=[
            SimulatedFailure(machine_id=e.machine_id, failure_mode_id=mode_ids[e.failure_mode],
                             onset=e.onset, failure=e.failure, restored=e.restored)
            for e in all_events
        ],
    )  # fmt: skip
    session.add(run)
    session.flush()
    return FleetResult(run=run, telemetry=telemetry, events=all_events)


def _add_scripted(
    spec: MachineSpec, events: list[FailureEvent], faults: list[ScriptedFault], now: datetime
) -> list[FailureEvent]:
    """Developing faults that fail ``days`` after ``now``, with onset well before ``now`` so the
    symptoms are visible in the history. Random events that overlap them are dropped."""
    added = []
    for _, mode, days, severity in faults:
        if mode not in spec.failure_modes:
            raise ValueError(f"Machine {spec.machine_id} cannot have failure mode {mode}")
        failure = now + timedelta(days=days)
        onset = failure - timedelta(days=sum(PROFILES[mode].degradation_days) / 2)
        response_h = spec.sla_response_hours + 12
        restored = failure + timedelta(hours=response_h + spec.repair_hours.get(mode, 4))
        added.append(FailureEvent(spec.machine_id, mode, onset, failure, restored,
                                  severity=severity))  # fmt: skip
    # Keep random events that end before the scripted fault starts (with a week's margin),
    # so the machine is healthy apart from the scripted fault.
    first_onset = min(e.onset for e in added)
    kept = [e for e in events if e.restored + timedelta(days=7) < first_onset]
    return sorted(kept + added, key=lambda e: e.failure)
