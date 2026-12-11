"""Turn raw hourly telemetry into daily health features per machine.

Approach (standard condition-monitoring practice):

1. **Adaptive, machine-specific baseline.** For every signal, fit a linear model of what
   the signal *should* be given the operating conditions (load, room temperature, position
   in the service interval). It is refitted every two weeks per machine on the window from
   120 to 45 days back, with robust trimming. The lag keeps a developing fault out of its
   own baseline; the regular refit follows the seasons. The days before every breakdown
   known at that time are left out (and replaced by older healthy days): otherwise a past
   fault is learned as "normal" and distorts all later readings. Until enough history
   exists, the first ``initial_days`` are used.
2. **Residual z-scores.** ``z = (actual - expected) / robust std of baseline residuals``.
   A healthy machine has z ≈ 0 whatever the season or load.
3. **Daily features.** Per machine and day: median z per signal, its 7-day trend
   (slope in σ per day), pressure instability, and how many hours the machine ran.
   Days without running hours carry the last known values forward (max 3 days), but
   never across a breakdown: after a repair the machine starts from fresh readings.
4. **Fault state.** ``down_now`` tells whether the controller reports a fault stop at the
   end of the day. Such machines need a corrective repair, not a prediction.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

# Signals that get a residual z-score.
MONITORED = [
    "discharge_temp_c",
    "oil_temp_c",
    "motor_winding_temp_c",
    "motor_current_a",
    "vibration_rms_mm_s",
    "vibration_bearing_band_g",
    "air_filter_dp_mbar",
    "separator_dp_bar",
    "dew_point_c",
    "discharge_pressure_bar",
    "load_ratio",
]

TREND_DAYS = 7
FFILL_DAYS = 3
BASELINE_WINDOW = (120, 45)  # days back: [t - 120d, t - 45d)
MIN_BASELINE_DAYS = 30
REFIT_DAYS = 14
# Days before a breakdown that count as "fault developing" and are kept out of baselines.
FAULT_LEAD_DAYS = 45
MAX_BASELINE_AGE_DAYS = 270  # how far back to look for healthy days instead


@dataclass(frozen=True)
class MachineInfo:
    machine_id: int
    service_interval_h: int
    oil_free: bool
    has_dryer: bool


def feature_columns() -> list[str]:
    cols = []
    for s in MONITORED:
        cols += [f"z_{s}", f"slope_{s}"]
    return cols + ["pressure_instability", "run_hours", "oil_free", "has_dryer"]


def _design(df: pd.DataFrame, signal: str, interval: int) -> np.ndarray:
    phase = np.mod(df["running_hours"].to_numpy(), interval) / interval
    cols = [np.ones(len(df)), df["ambient_temp_c"].to_numpy(), phase]
    if signal != "load_ratio":
        cols.append(df["load_ratio"].to_numpy())
    return np.column_stack(cols)


def _robust_fit(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float] | None:
    ok = np.isfinite(y) & np.isfinite(x).all(axis=1)
    x, y = x[ok], y[ok]
    if len(y) < 50:
        return None
    keep = np.ones(len(y), dtype=bool)
    ridge = 1e-6 * np.eye(x.shape[1])
    for _ in range(3):
        xk = x[keep]
        coef = np.linalg.solve(xk.T @ xk + ridge, xk.T @ y[keep])
        resid = y - x @ coef
        mad = 1.4826 * np.median(np.abs(resid[keep] - np.median(resid[keep])))
        keep = np.abs(resid) <= 3 * max(mad, 1e-9)
    return coef, max(mad, 1e-6)


def _next_breakdown(tel: pd.DataFrame, ts: np.ndarray) -> np.ndarray:
    """Start of the next fault stop after each time in ``ts`` (NaT if none)."""
    fault = tel["fault"].to_numpy().astype(bool)
    starts = tel["ts"].to_numpy()[fault & ~np.r_[False, fault[:-1]]]
    padded = np.append(starts, np.datetime64("NaT", "ns"))
    return padded[np.searchsorted(starts, ts)]


def _baseline_rows(
    ts: np.ndarray, breakdown: np.ndarray, at: np.datetime64, start: np.datetime64
) -> np.ndarray | None:
    """Rows for the baseline used from ``at`` on: the latest healthy days that are old
    enough. None if there are too few. Only breakdowns before ``at`` are known."""
    day = np.timedelta64(1, "D")
    newest, length = BASELINE_WINDOW[1], BASELINE_WINDOW[0] - BASELINE_WINDOW[1]
    lo = np.searchsorted(ts, max(start, at - MAX_BASELINE_AGE_DAYS * day))
    hi = np.searchsorted(ts, at - newest * day)
    rows = np.arange(lo, hi)
    # NaT compares as False, so rows without a later breakdown stay.
    developing = (breakdown[rows] < at) & (breakdown[rows] - ts[rows] <= FAULT_LEAD_DAYS * day)
    rows = rows[~developing]
    dates = ts[rows].astype("datetime64[D]")
    latest = np.unique(dates)[-length:]
    if len(latest) < MIN_BASELINE_DAYS:
        return None
    return rows[dates >= latest[0]]


def _residual_z(
    run: pd.DataFrame, signal: str, interval: int, initial_days: int, breakdown: np.ndarray
) -> np.ndarray:
    """Residual z-scores with a baseline refitted every REFIT_DAYS on a lagged window.

    ``run`` must be sorted by ``ts``; ``breakdown``: next breakdown after each row.
    """
    z = np.full(len(run), np.nan)
    if run[signal].notna().sum() < 50:
        return z  # signal not available (e.g. no dryer)
    ts = run["ts"].to_numpy()
    start = run["ts"].min().normalize().to_datetime64()
    day = np.timedelta64(1, "D")
    x_all = _design(run, signal, interval)
    y_all = run[signal].to_numpy()
    pos = lambda t: int(np.searchsorted(ts, t))  # noqa: E731
    week_start = start
    while week_start <= ts[-1]:
        week_end = week_start + REFIT_DAYS * day
        lo = max(start, week_start - BASELINE_WINDOW[0] * day)
        hi = week_start - BASELINE_WINDOW[1] * day
        if (hi - lo) < MIN_BASELINE_DAYS * day:
            lo, hi = start, start + initial_days * day
        a, b = pos(week_start), pos(week_end)
        if b > a:
            rows = _baseline_rows(ts, breakdown, week_start, start)
            if rows is None:
                rows = np.arange(pos(lo), pos(hi))
            fit = _robust_fit(x_all[rows], y_all[rows])
            if fit is not None:
                coef, scale = fit
                z[a:b] = (y_all[a:b] - x_all[a:b] @ coef) / scale
        week_start = week_end
    return z


def machine_daily_features(
    tel: pd.DataFrame, info: MachineInfo, initial_days: int = 60
) -> pd.DataFrame:
    """Daily features for one machine. ``tel`` = hourly rows of this machine."""
    tel = tel.sort_values("ts")
    if "fault" not in tel:
        tel = tel.assign(fault=0)
    run = tel[tel["running"] == 1].copy()
    days = pd.date_range(tel["ts"].min().normalize(), tel["ts"].max().normalize(), freq="D")
    run["date"] = run["ts"].dt.normalize()
    breakdown = _next_breakdown(tel, run["ts"].to_numpy())

    out = pd.DataFrame(index=days)
    out.index.name = "date"
    for s in MONITORED:
        run[f"z_{s}"] = _residual_z(run, s, info.service_interval_h, initial_days, breakdown)
        out[f"z_{s}"] = run.groupby("date")[f"z_{s}"].median()

    if "z_discharge_pressure_bar" in run:
        # Robust daily spread (IQR-based std) of the pressure z-score; ≈ 1.0 when normal.
        q = run.groupby("date")["z_discharge_pressure_bar"].quantile([0.25, 0.75]).unstack()
        out["pressure_instability"] = (q[0.75] - q[0.25]) / 1.349
    else:
        out["pressure_instability"] = np.nan
    out["run_hours"] = run.groupby("date").size().reindex(days, fill_value=0).astype(float)

    by_day = tel.assign(date=tel["ts"].dt.normalize()).groupby("date")["fault"]
    fault_day = by_day.max().reindex(days, fill_value=0).astype(bool)
    out["down_now"] = by_day.last().reindex(days, fill_value=0).astype(bool)

    # Carry values over idle days, but never across a breakdown.
    zcols = [f"z_{s}" for s in MONITORED] + ["pressure_instability"]
    segment = fault_day.cumsum()
    out[zcols] = out[zcols].groupby(segment).ffill(limit=FFILL_DAYS)

    # 7-day linear trend of the daily z-score (σ per day), closed form on a rolling window.
    t = pd.Series(np.arange(len(out), dtype=float), index=out.index)
    for s in MONITORED:
        y = out[f"z_{s}"]
        ok = y.notna()
        tt = t.where(ok)
        roll = lambda v: v.rolling(TREND_DAYS, min_periods=3).mean()  # noqa: E731
        cov = roll(tt * y) - roll(tt) * roll(y)
        var = roll(tt * tt) - roll(tt) ** 2
        out[f"slope_{s}"] = cov / var.where(var > 1e-9)

    out["oil_free"] = float(info.oil_free)
    out["has_dryer"] = float(info.has_dryer)
    out.insert(0, "machine_id", info.machine_id)
    return out.reset_index()[["date", "machine_id", "down_now", *feature_columns()]]


def daily_features(
    telemetry: pd.DataFrame, machines: list[MachineInfo], initial_days: int = 60
) -> pd.DataFrame:
    """Daily features for the whole fleet. One row per machine and calendar day.

    A row describes the state at the *end* of that day (t = date + 1 day).
    """
    by_id = {m.machine_id: m for m in machines}
    frames = [
        machine_daily_features(g, by_id[mid], initial_days)
        for mid, g in telemetry.groupby("machine_id")
        if mid in by_id
    ]
    return pd.concat(frames, ignore_index=True)
