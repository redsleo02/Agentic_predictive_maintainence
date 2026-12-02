"""Synthetic compressor fleet: sensor telemetry with labelled failure events."""

from apm.simulator.fleet import FleetResult, load_specs, run_fleet
from apm.simulator.machine import (
    SIGNAL_COLUMNS,
    FailureEvent,
    MachineSpec,
    sample_events,
    schedule_mask,
    simulate_machine,
)
from apm.simulator.profiles import PROFILES, Effect, FailureProfile

__all__ = [
    "PROFILES",
    "SIGNAL_COLUMNS",
    "Effect",
    "FailureEvent",
    "FailureProfile",
    "FleetResult",
    "MachineSpec",
    "load_specs",
    "run_fleet",
    "sample_events",
    "schedule_mask",
    "simulate_machine",
]
