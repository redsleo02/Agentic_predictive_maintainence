"""Scripted faults for a presentation.

The random demo fleet is calibrated to a realistic failure rate, so a typical week has only
a few jobs. A scenario adds faults that are visible "now" on top of the random ones, so
that the demo week shows the whole system: a breakdown, urgent and less urgent jobs,
several skills and customers with different operating hours.

Only the sensor simulation is scripted. The faults reach the portal through the normal
pipeline (sensors, prediction, scheduling). The strategy evaluation
(``apm evaluate-strategies``) draws its own random faults and ignores scenarios.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from apm.simulator.machine import FailureEvent, MachineSpec


@dataclass(frozen=True)
class ScriptedFault:
    machine_id: int
    failure_mode: str
    onset_days_ago: float
    fails_in_days: float  # negative: already broken down at the reference date
    severity: float = 1.0

    def event(self, spec: MachineSpec, reference_date: datetime) -> FailureEvent:
        failure = reference_date + timedelta(days=self.fails_in_days)
        repair_h = spec.repair_hours.get(self.failure_mode, 4)
        restored = failure + timedelta(hours=spec.sla_response_hours + 24 + repair_h)
        return FailureEvent(
            self.machine_id, self.failure_mode,
            onset=reference_date - timedelta(days=self.onset_days_ago),
            failure=failure, restored=restored, severity=self.severity,
        )  # fmt: skip


@dataclass(frozen=True)
class Scenario:
    seed: int  # machine numbers refer to the demo fleet of this seed
    faults: tuple[ScriptedFault, ...]


SCENARIOS = {
    # Together with the random faults of fleet 2 (machine 10 down, 16 and 42 at risk):
    # eleven jobs, two machines down.
    "pitch": Scenario(
        seed=2,
        faults=(
            # Rheinpharm Mannheim: broke down on Sunday afternoon, Code Red
            ScriptedFault(12, "INLET_VALVE_LEAK", 14, -0.4),
            # Schwaben Automotive Stuttgart: all-day repair before the audit from Thursday
            ScriptedFault(16, "OIL_DEGRADATION", 33, 4, 1.3),
            ScriptedFault(31, "BEARING_WEAR", 30, 9),
            # Donau Druckerei Augsburg: refrigeration skill, before the large print order
            ScriptedFault(39, "DRYER_FAILURE", 15, 5, 1.3),
            # Alpenblick Molkerei Kempten: runs around the clock
            ScriptedFault(21, "OIL_SEPARATOR_CLOG", 36, 18),
            # Neckar Metallbau Stuttgart: a second all-day repair, needs an airend specialist
            ScriptedFault(11, "BEARING_WEAR", 38, 14),
            # Smaller plants that stand still at night and at the weekend
            ScriptedFault(23, "OIL_SEPARATOR_CLOG", 30, 20),
            ScriptedFault(47, "AIR_FILTER_CLOG", 22, 18),
            ScriptedFault(35, "AIR_FILTER_CLOG", 24, 12),
        ),
    )
}


def apply_scenario(
    scenario: Scenario, spec: MachineSpec, events: list[FailureEvent], reference_date: datetime
) -> list[FailureEvent]:
    """Random ``events`` of one machine plus its scripted faults. A scripted fault replaces
    random faults that overlap with it."""
    for f in scenario.faults:
        if f.machine_id != spec.machine_id:
            continue
        if f.failure_mode not in spec.failure_modes:
            raise ValueError(f"Machine {spec.machine_id} cannot have {f.failure_mode}")
        new = f.event(spec, reference_date)
        events = [e for e in events if e.restored < new.onset or e.onset > new.restored]
        events = sorted([*events, new], key=lambda e: e.failure)
    return events
