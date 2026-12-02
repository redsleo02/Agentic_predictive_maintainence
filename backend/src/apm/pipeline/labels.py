"""Training / evaluation labels from failure records.

For a machine-day row (state at end of day, ``t = date + 1 day``):

- ``fail_7d`` / ``fail_30d``: a failure happens in ``(t, t + horizon]``
- ``rul_days``: days until the next failure (NaN if none known)
- ``failure_mode``: mode of the next failure if the machine is already degrading
  towards it (onset <= t), else ``"NONE"``
- ``down``: machine is broken down at t (excluded from training and evaluation)
- ``label_known_7d`` / ``label_known_30d``: the horizon is fully observed

In production these labels come from the service history (corrective jobs with fault
codes). For training at "now" only failures before ``known_until`` may be used.
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

HORIZONS = (7, 30)


def build_labels(
    days: pd.DataFrame, events: pd.DataFrame, known_until: datetime | pd.Timestamp
) -> pd.DataFrame:
    """``days``: columns machine_id, date. ``events``: machine_id, failure_mode, onset,
    failure, restored. Returns ``days`` plus label columns (same row order)."""
    known_until = pd.Timestamp(known_until)
    ev = events[events["failure"] < known_until]
    out = days[["machine_id", "date"]].copy()
    t = out["date"] + pd.Timedelta(days=1)

    rul = np.full(len(out), np.nan)
    mode = np.array(["NONE"] * len(out), dtype=object)
    down = np.zeros(len(out), dtype=bool)

    for mid, idx in out.groupby("machine_id").groups.items():
        e = ev[ev["machine_id"] == mid].sort_values("failure")
        if e.empty:
            continue
        tt = t.loc[idx].to_numpy()
        failures = e["failure"].to_numpy()
        # next failure strictly after t
        pos = np.searchsorted(failures, tt, side="right")
        has_next = pos < len(failures)
        nxt = np.where(has_next, pos, 0)
        delta = (failures[nxt] - tt) / np.timedelta64(1, "D")
        rul_m = np.where(has_next, delta, np.nan)
        onsets = e["onset"].to_numpy()[nxt]
        modes = e["failure_mode"].to_numpy()[nxt]
        degrading = has_next & (onsets <= tt)
        rul[out.index.get_indexer(idx)] = rul_m
        mode[out.index.get_indexer(idx)] = np.where(degrading, modes, "NONE")
        for f, r in zip(e["failure"], e["restored"], strict=True):
            down[out.index.get_indexer(idx)] |= (tt >= np.datetime64(f)) & (tt < np.datetime64(r))

    out["rul_days"] = rul
    out["failure_mode"] = mode
    out["down"] = down
    for h in HORIZONS:
        out[f"fail_{h}d"] = (out["rul_days"] <= h).astype(int)
        out[f"label_known_{h}d"] = (t + pd.Timedelta(days=h)) <= known_until
    return out
