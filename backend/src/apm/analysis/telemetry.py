"""Cached access to the simulated telemetry and compact per-machine summaries.

The diagnosis agent reads the curves through ``sensor_history``: per signal and day the raw
median over running hours and the deviation from this machine's own normal value, corrected
for load, room temperature and service phase (same baseline model as the health features).
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd

from apm.pipeline import MachineInfo, machine_daily_features
from apm.seed.reference import SIGNALS

HISTORY_SIGNALS = [
    "load_ratio",
    "ambient_temp_c",
    "discharge_pressure_bar",
    "discharge_temp_c",
    "oil_temp_c",
    "motor_current_a",
    "motor_winding_temp_c",
    "vibration_rms_mm_s",
    "vibration_bearing_band_g",
    "air_filter_dp_mbar",
    "separator_dp_bar",
    "dew_point_c",
]
BASELINE_DAYS = (60, 30)  # days before "now": [now - 60 d, now - 30 d)


@lru_cache(maxsize=2)
def load_telemetry(path: str) -> pd.DataFrame:
    return pd.read_parquet(path)


def sensor_history(tel: pd.DataFrame, info: MachineInfo, now: pd.Timestamp, days: int) -> dict:
    """Last ``days`` days per signal: raw daily medians and corrected deviations (σ)."""
    now = pd.Timestamp(now)
    machine_id = info.machine_id
    full = tel[(tel.machine_id == machine_id) & (tel.ts < now)]
    rows = full[full.ts >= now - pd.Timedelta(days=BASELINE_DAYS[0])]
    if rows.empty:
        return {"machine_id": machine_id, "error": "No telemetry for this machine"}
    feats = machine_daily_features(full, info).set_index("date")
    run = rows[rows.running == 1].assign(date=lambda d: d.ts.dt.normalize())
    start = now.normalize() - pd.Timedelta(days=days)
    dates = pd.date_range(start, now.normalize() - pd.Timedelta(days=1), freq="D")
    base_lo = now - pd.Timedelta(days=BASELINE_DAYS[0])
    base_hi = now - pd.Timedelta(days=BASELINE_DAYS[1])

    daily = run.groupby("date")
    hours = daily.size().reindex(dates, fill_value=0)
    fault = rows.assign(date=rows.ts.dt.normalize()).groupby("date")["fault"].max()
    signals = {}
    for sig in HISTORY_SIGNALS:
        if sig not in run or run[sig].notna().sum() < 24:
            continue  # not fitted on this machine (e.g. no dryer, oil-free)
        med = daily[sig].median()
        base = med[(med.index >= base_lo.normalize()) & (med.index < base_hi.normalize())]
        recent = med.reindex(dates)
        b_mean, b_std = float(base.mean()), float(base.std())
        last3 = recent.dropna().tail(3)
        change = (
            None
            if last3.empty or not np.isfinite(b_std) or b_std == 0 or not np.isfinite(b_mean)
            else round((float(last3.median()) - b_mean) / b_std, 1)
        )
        entry = {
            "label": SIGNALS.get(sig, sig),
            "raw_daily_median": [_r(v) for v in recent],
            "raw_baseline_mean": _r(b_mean),
            "raw_last_3_days_vs_baseline_sigma": change,
        }
        if f"z_{sig}" in feats:
            z = feats[f"z_{sig}"].reindex(dates)
            entry["corrected_deviation_sigma"] = [None if pd.isna(v) else round(float(v), 1)
                                                  for v in z]  # fmt: skip
            slope = feats[f"slope_{sig}"].reindex(dates).dropna()
            entry["trend_sigma_per_day_last_7d"] = (
                None if slope.empty else round(float(slope.iloc[-1]), 2)
            )
        signals[sig] = entry
    return {
        "machine_id": machine_id,
        "days": [str(d.date()) for d in dates],
        "running_hours_per_day": [int(h) for h in hours],
        "fault_stop_days": [str(d.date()) for d, v in fault.items() if v and d >= start],
        "baseline_window": f"{base_lo.date()} to {(base_hi - pd.Timedelta(days=1)).date()}",
        "note": "corrected_deviation_sigma is the daily deviation from this machine's normal "
                "value given load, room temperature and service phase (0 = normal, |x| > 2 is "
                "notable); use it for diagnosis. raw_* values are uncorrected daily medians over "
                "running hours (seasonal effects included); null = machine did not run.",
        "signals": signals,
    }  # fmt: skip


def _r(v) -> float | None:
    if v is None or not np.isfinite(v):
        return None
    return float(f"{v:.3g}") if abs(v) < 10 else round(float(v), 1)
