"""Common interface for all analyzers (rule-based, ML, later TimesNet / OpenTSLM)."""

from __future__ import annotations

from typing import Protocol

import numpy as np
import pandas as pd

from apm.seed.reference import SIGNALS

# Columns every analyzer returns (one row per input feature row).
PREDICTION_COLUMNS = [
    "p_fail_7d",
    "p_fail_30d",
    "failure_mode",  # most likely failure mode, "NONE" if healthy
    "mode_confidence",
    "rul_days",  # NaN if no failure expected
    "health_score",  # 0 (about to fail) .. 100 (healthy)
    "explanation",  # only filled when predict(..., explain_rows=True)
]

# Which features show which failure mode, with direction (+1 = rises, -1 = falls).
SIGNATURES: dict[str, list[tuple[str, float]]] = {
    "BEARING_WEAR": [("vibration_bearing_band_g", 1), ("vibration_rms_mm_s", 1)],
    "AIR_FILTER_CLOG": [("air_filter_dp_mbar", 1), ("load_ratio", 1)],
    "OIL_DEGRADATION": [("oil_temp_c", 1), ("discharge_temp_c", 1)],
    "OIL_SEPARATOR_CLOG": [("separator_dp_bar", 1), ("motor_current_a", 1)],
    "INLET_VALVE_LEAK": [("pressure_instability", 1), ("discharge_pressure_bar", -1)],
    "MOTOR_OVERHEAT": [("motor_winding_temp_c", 1), ("motor_current_a", 1)],
    "COOLER_FOULING": [("discharge_temp_c", 1), ("oil_temp_c", 1)],
    "DRYER_FAILURE": [("dew_point_c", 1)],
}

MODE_NAMES = {
    "BEARING_WEAR": "airend bearing wear",
    "AIR_FILTER_CLOG": "clogged air filter",
    "OIL_DEGRADATION": "lubricant degradation",
    "OIL_SEPARATOR_CLOG": "clogged oil separator",
    "INLET_VALVE_LEAK": "inlet valve malfunction",
    "MOTOR_OVERHEAT": "motor overheating",
    "COOLER_FOULING": "cooler fouling",
    "DRYER_FAILURE": "refrigerated dryer fault",
}


class Analyzer(Protocol):
    name: str

    def fit(self, features: pd.DataFrame, labels: pd.DataFrame) -> Analyzer: ...

    def predict(self, features: pd.DataFrame, explain_rows: bool = True) -> pd.DataFrame: ...


def health_score(p_fail_30d: np.ndarray, p_fail_7d: np.ndarray) -> np.ndarray:
    """100 = healthy; weights near-term risk more than the 30-day risk."""
    risk = np.clip(0.4 * p_fail_30d + 0.6 * p_fail_7d, 0, 1)
    return np.round(100 * (1 - risk), 1)


def signal_deviation(features: pd.DataFrame, feature: str) -> pd.Series:
    """Deviation from normal in σ for a signature feature (vectorised)."""
    if feature == "pressure_instability":
        return features["pressure_instability"] - 1.0
    return features[f"z_{feature}"]


def _signal_value(row: pd.Series, feature: str) -> float:
    if feature == "pressure_instability":
        return float(row.get("pressure_instability", np.nan)) - 1.0
    return float(row.get(f"z_{feature}", np.nan))


def explain(row: pd.Series, mode: str, p30: float, rul: float) -> str:
    """Short technician-readable explanation built from the strongest deviations."""
    if mode == "NONE" or p30 < 0.2:
        return "All monitored signals within this machine's normal range."
    parts = []
    for feat, sign in SIGNATURES.get(mode, []):
        z = _signal_value(row, feat)
        if not np.isfinite(z) or sign * z < 1.5:
            continue
        label = (
            "Pressure fluctuation"
            if feat == "pressure_instability"
            else SIGNALS.get(feat, feat).split("(")[0].strip()
        )
        slope = row.get(f"slope_{feat}", np.nan)
        trend = f", trend {slope:+.1f}σ/day" if np.isfinite(slope) and abs(slope) >= 0.1 else ""
        direction = "above" if sign * z > 0 and z > 0 else "below"
        parts.append(f"{label} {abs(z):.1f}σ {direction} normal{trend}")
    evidence = "; ".join(parts) if parts else "Weak deviations in related signals"
    when = f" Estimated failure in ~{rul:.0f} days." if np.isfinite(rul) else ""
    return f"Likely {MODE_NAMES.get(mode, mode)}: {evidence}.{when}"
