"""Physics-lite simulation of one compressor.

Healthy-machine assumptions (typical values for air-cooled screw compressors):

- Runs only within the customer's usage schedule. Non-24/7 plants close between
  24 Dec and 1 Jan.
- Air demand (load ratio) wanders slowly (AR(1) process) around a machine-specific level.
- Room temperature = German seasonal outdoor curve + day/night swing + 8 °C compressor room.
- Oil-injected: discharge ≈ room + 52 + 18·load °C (≈ 75–95 °C).
  Oil-free (2-stage): discharge ≈ room + 150 + 25·load °C.
- Motor current ≈ rated current · (0.35 + 0.65·load). Rated current ≈ 1.73 A/kW at 400 V.
- Filter and separator pressure drop rise slowly within each service interval and reset
  at the regular service.
- Physical sensors report NaN while the machine is stopped.

Failure events (see ``profiles.py``) are added on top. When an event reaches
functional failure the machine is down until the corrective repair is finished. If the
event was repaired preventively before failure, the machine is only unavailable for the
repair itself.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from apm.simulator.profiles import PROFILES, RATE_CALIBRATION

SIGNAL_COLUMNS = [
    "running",
    "fault",  # 1 = stopped by a failure (controller fault state), waiting for repair
    "load_ratio",
    "discharge_pressure_bar",
    "discharge_temp_c",
    "oil_temp_c",
    "ambient_temp_c",
    "motor_current_a",
    "motor_winding_temp_c",
    "vibration_rms_mm_s",
    "vibration_bearing_band_g",
    "air_filter_dp_mbar",
    "separator_dp_bar",
    "dew_point_c",
    "running_hours",
]

_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_PHYSICAL = [
    c for c in SIGNAL_COLUMNS if c not in ("running", "fault", "load_ratio", "running_hours")
]
_PHYSICAL.remove("ambient_temp_c")


@dataclass(frozen=True)
class MachineSpec:
    machine_id: int
    model_code: str
    oil_free: bool
    power_kw: float
    has_dryer: bool
    variable_speed: bool
    service_interval_h: int
    usage_pattern: str
    weekly_hours: dict[str, list[list[str]]]
    install_date: date
    sla_response_hours: int
    failure_modes: tuple[str, ...]
    repair_hours: dict[str, float] = field(default_factory=dict)
    running_hours_at_start: float = 0.0


@dataclass
class FailureEvent:
    machine_id: int
    failure_mode: str
    onset: datetime
    failure: datetime  # time of functional failure if nothing is done
    restored: datetime  # end of corrective repair after failure
    # Set by a maintenance strategy: repair before failure avoids the breakdown.
    repair_start: datetime | None = None
    repair_end: datetime | None = None
    # How pronounced this event's symptoms are (1.0 = as in the profile).
    severity: float = 1.0

    @property
    def prevented(self) -> bool:
        return self.repair_start is not None and self.repair_start < self.failure

    @property
    def degradation_end(self) -> datetime:
        return self.repair_start if self.prevented else self.failure


# --------------------------------------------------------------------------- schedule


def _minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def schedule_mask(index: pd.DatetimeIndex, weekly: dict, pattern: str) -> np.ndarray:
    """True where the machine is scheduled to run."""
    minute = index.hour * 60 + index.minute
    weekday = index.day_of_week
    mask = np.zeros(len(index), dtype=bool)
    for d, name in enumerate(_DAYS):
        on_day = weekday == d
        for start, end in weekly.get(name, []):
            mask |= on_day & (minute >= _minutes(start)) & (minute < _minutes(end))
    if pattern != "continuous":
        holiday = ((index.month == 12) & (index.day >= 24)) | (
            (index.month == 1) & (index.day <= 1)
        )
        mask &= ~holiday
    return mask


# --------------------------------------------------------------------------- events


def sample_events(
    spec: MachineSpec,
    start: datetime,
    end: datetime,
    expected_running_hours: float,
    rng: np.random.Generator,
) -> list[FailureEvent]:
    """Draw failure events whose failure time falls in [start, end).

    Onsets may lie before ``start`` (machine already degrading when data begins).
    Events of the same mode do not overlap.
    """
    age_years = max(0.0, (start.date() - spec.install_date).days / 365)
    age_factor = 1 + 0.08 * age_years
    span_s = (end - start).total_seconds()
    events: list[FailureEvent] = []
    for code in spec.failure_modes:
        profile = PROFILES[code]
        lam = (profile.rate_per_4000h * RATE_CALIBRATION * expected_running_hours / 4000
               * age_factor)  # fmt: skip
        n = rng.poisson(lam)
        failures = sorted(start + timedelta(seconds=float(s)) for s in rng.uniform(0, span_s, n))
        last_restored = None
        for failure in failures:
            onset = failure - timedelta(days=float(rng.uniform(*profile.degradation_days)))
            if last_restored is not None and onset < last_restored:
                continue
            response_h = spec.sla_response_hours * rng.uniform(0.5, 1.5) + rng.uniform(4, 24)
            restored = failure + timedelta(hours=response_h + spec.repair_hours.get(code, 4))
            severity = float(rng.uniform(0.6, 1.3))
            events.append(
                FailureEvent(spec.machine_id, code, onset, failure, restored, severity=severity)
            )
            last_restored = restored
    return sorted(events, key=lambda e: e.failure)


# --------------------------------------------------------------------------- signals


def _window(index: pd.DatetimeIndex, a: datetime, b: datetime) -> np.ndarray:
    return (index >= pd.Timestamp(a)) & (index < pd.Timestamp(b))


def simulate_machine(
    spec: MachineSpec,
    index: pd.DatetimeIndex,
    events: list[FailureEvent],
    rng: np.random.Generator,
    glitches: bool = True,
    stops: list[tuple[datetime, datetime]] | None = None,
) -> pd.DataFrame:
    """``stops``: extra planned maintenance stops (e.g. visits that found no fault)."""
    n = len(index)
    step_h = (index[1] - index[0]).total_seconds() / 3600 if n > 1 else 1.0

    # --- availability -------------------------------------------------------
    unavailable = np.zeros(n, dtype=bool)
    fault = np.zeros(n, dtype=bool)
    for e in events:
        if e.prevented:
            unavailable |= _window(index, e.repair_start, e.repair_end or e.repair_start)
        else:
            fault |= _window(index, e.failure, e.restored)
    unavailable |= fault
    for a, b in stops or []:
        unavailable |= _window(index, a, b)
    running = schedule_mask(index, spec.weekly_hours, spec.usage_pattern) & ~unavailable

    # --- environment & demand -------------------------------------------------
    doy = index.day_of_year.to_numpy()
    hour = index.hour.to_numpy() + index.minute.to_numpy() / 60
    outdoor = (
        10 + 9 * np.sin(2 * np.pi * (doy - 110) / 365) + 3 * np.sin(2 * np.pi * (hour - 9) / 24)
    )
    room = outdoor + 8 + rng.normal(0, 1.0, n)
    # Day-to-day variation in operating conditions (ventilation, product mix, ...).
    day_codes = (index.normalize() - index[0].normalize()).days.to_numpy()
    day_offset = rng.normal(0, 1.5, day_codes.max() + 1)[day_codes]

    base_load = rng.uniform(0.45, 0.85)
    ar = np.zeros(n)
    eps = rng.normal(0, 0.05, n)
    for i in range(1, n):
        ar[i] = 0.9 * ar[i - 1] + eps[i]
    load = np.clip(base_load + ar, 0.05, 1.0)

    # --- degradation per effect ---------------------------------------------
    add: dict[str, np.ndarray] = {}
    mul: dict[str, np.ndarray] = {}
    noise: dict[str, np.ndarray] = {}
    for e in events:
        profile = PROFILES[e.failure_mode]
        w = _window(index, e.onset, e.degradation_end)
        if not w.any():
            continue
        total = (e.failure - e.onset).total_seconds()
        x = np.zeros(n)
        x[w] = (index[w] - pd.Timestamp(e.onset)).total_seconds() / total
        amb = np.clip(1 + (room - 18) / 20, 0.5, 2.0) if profile.ambient_sensitive else 1.0
        for eff in profile.effects:
            contrib = eff.magnitude * e.severity * x**eff.exponent * amb
            target = {"add": add, "mul": mul, "noise": noise}[eff.kind]
            target[eff.signal] = target.get(eff.signal, 0) + contrib

    def a(sig: str) -> np.ndarray | float:
        return add.get(sig, 0.0)

    def m(sig: str) -> np.ndarray | float:
        return 1 + mul.get(sig, 0.0)

    def s(sig: str) -> np.ndarray | float:
        return 1 + noise.get(sig, 0.0)

    load = np.clip(load + a("load_ratio"), 0.05, 1.0)

    # --- healthy signals + effects ----------------------------------------------
    run_h = np.cumsum(running) * step_h + spec.running_hours_at_start
    since_service = np.mod(run_h, spec.service_interval_h) / spec.service_interval_h
    rated_a = spec.power_kw * 1.73
    setpoint = 7.0 if spec.oil_free else 7.5

    out = pd.DataFrame(index=index)
    out["running"] = running.astype(np.int8)
    out["fault"] = fault.astype(np.int8)
    out["load_ratio"] = np.where(running, load, 0.0)
    out["discharge_pressure_bar"] = (
        setpoint
        - 0.15 * load
        + a("discharge_pressure_bar")
        + rng.normal(0, 0.08, n) * s("discharge_pressure_bar")
    )
    if spec.oil_free:
        discharge = room + 150 + 25 * load
        oil = room + 35 + 10 * load
    else:
        discharge = room + 52 + 18 * load
        oil = discharge - 6
    out["discharge_temp_c"] = discharge + a("discharge_temp_c") + day_offset + rng.normal(0, 1.5, n)
    out["oil_temp_c"] = oil + a("oil_temp_c") + day_offset + rng.normal(0, 1.2, n)
    out["ambient_temp_c"] = room
    out["motor_current_a"] = rated_a * (0.35 + 0.65 * load) * m("motor_current_a") + rng.normal(
        0, 0.01 * rated_a, n
    )
    out["motor_winding_temp_c"] = (
        room + 35 + 45 * load + a("motor_winding_temp_c") + day_offset + rng.normal(0, 2.0, n)
    )
    out["vibration_rms_mm_s"] = (
        (1.8 if spec.oil_free else 1.2)
        + 0.8 * load
        + a("vibration_rms_mm_s")
        + rng.normal(0, 0.2, n)
    )
    out["vibration_bearing_band_g"] = np.abs(
        0.04 + a("vibration_bearing_band_g") + rng.normal(0, 0.015, n)
    )
    out["air_filter_dp_mbar"] = (
        (18 + 12 * since_service) * (0.6 + 0.4 * load)
        + a("air_filter_dp_mbar")
        + rng.normal(0, 2.5, n)
    )
    out["separator_dp_bar"] = (
        np.nan
        if spec.oil_free
        else 0.15 + 0.15 * since_service + a("separator_dp_bar") + rng.normal(0, 0.02, n)
    )
    out["dew_point_c"] = (
        3 + 0.08 * (room - 20) + a("dew_point_c") + rng.normal(0, 0.8, n)
        if spec.has_dryer
        else np.nan
    )
    out["running_hours"] = np.round(run_h, 2)

    out.loc[~running, _PHYSICAL] = np.nan
    if glitches:
        # Real sensor data is messy: short spikes and missing values.
        for col in _PHYSICAL:
            spike = rng.random(n) < 0.002
            out.loc[spike, col] *= rng.uniform(1.2, 1.6, spike.sum())
            out.loc[rng.random(n) < 0.005, col] = np.nan
    out.index.name = "ts"
    out.insert(0, "machine_id", spec.machine_id)
    return out.reset_index()
