"""Cut the fleet's sensor history into labelled windows (no TimeNet needed here).

A window is one machine's hourly readings for the ``WINDOW_DAYS`` before a date ``t``. Its
label is what is really wrong with the machine at ``t`` (simulator truth).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

import numpy as np
import pandas as pd

from apm.agents.evaluation import truth_at

WINDOW_DAYS = 28
STEP_DAYS = 7
NO_FAULT = "NONE"
SPLIT_SHARES = {"train": 0.7, "validation": 0.15, "test": 0.15}


@dataclass(frozen=True)
class Window:
    machine_id: int
    start: pd.Timestamp
    end: pd.Timestamp  # exclusive: "now" for this window
    labels: tuple[str, ...]  # failure modes developing at ``end``, or (NO_FAULT,)
    days_to_failure: float | None
    split: str


def down_at(events: pd.DataFrame, machine_id: int, t: pd.Timestamp) -> bool:
    ev = events[events["machine_id"] == machine_id]
    return bool(((ev["failure"] <= t) & (ev["restored"] > t)).any())


def split_machines(
    counts: dict[int, Counter[str]], seed: int = 0, tries: int = 2000
) -> dict[int, str]:
    """Assign whole machines to train / validation / test.

    Windows of one machine overlap and share its character, so they must never be spread over
    several splits. ``counts``: windows per label of each machine. Of ``tries`` random
    assignments, the one that comes closest to ``SPLIT_SHARES`` for every label wins; a label
    missing from training counts as the worst miss.
    """
    ids = np.array(sorted(counts))
    labels = sorted(set().union(*counts.values()))
    table = np.array([[counts[m][x] for x in labels] for m in ids], dtype=float)
    table /= table.sum(axis=0)
    names, shares = list(SPLIT_SHARES), np.array(list(SPLIT_SHARES.values()))
    n_val = max(1, round(len(ids) * SPLIT_SHARES["validation"]))
    n_test = max(1, round(len(ids) * SPLIT_SHARES["test"]))
    slots = np.array([0] * (len(ids) - n_val - n_test) + [1] * n_val + [2] * n_test)
    rng = np.random.default_rng(seed)
    best, best_miss = slots, np.inf
    for _ in range(tries):
        group = rng.permutation(slots)
        got = np.array([table[group == g].sum(axis=0) for g in range(3)])
        miss = np.abs(got - shares[:, None]).sum() + 10 * (got[0] == 0).sum()
        if miss < best_miss:
            best, best_miss = group, miss
    return {int(m): names[g] for m, g in zip(ids, best, strict=True)}


def make_windows(
    events: pd.DataFrame,
    machine_ids: list[int],
    history_start: pd.Timestamp,
    now: pd.Timestamp,
    healthy_ratio: float = 2.0,
    seed: int = 0,
) -> list[Window]:
    """All windows with a fault, plus at most ``healthy_ratio`` times as many healthy ones.

    Left out because the right answer is debatable: machines standing still with a breakdown,
    faults that fail only after 30 days, and faults about to start (nothing to see yet).
    """
    ends = pd.date_range(now, history_start + pd.Timedelta(days=WINDOW_DAYS), freq=f"-{STEP_DAYS}D")
    rows = []
    for machine_id in machine_ids:
        for end in reversed(ends):
            truth = truth_at(events, machine_id, end)
            if truth["kind"] in ("fault", "none") and not down_at(events, machine_id, end):
                rows.append((machine_id, end, tuple(truth["modes"]) or (NO_FAULT,), truth["days"]))

    counts: dict[int, Counter[str]] = {m: Counter() for m in machine_ids}
    for machine_id, _, labels, _ in rows:
        counts[machine_id].update(labels)
    split = split_machines(counts, seed)

    # Thin out the healthy windows per split, so each split has the same mix.
    rng = np.random.default_rng(seed)
    keep = []
    for name in SPLIT_SHARES:
        mine = [r for r in rows if split[r[0]] == name]
        faults = [r for r in mine if r[3] is not None]
        healthy = [r for r in mine if r[3] is None]
        n = min(len(healthy), round(len(faults) * healthy_ratio))
        picked = rng.choice(len(healthy), size=n, replace=False) if n else []
        keep += faults + [healthy[i] for i in picked]
    keep.sort(key=lambda r: (r[0], r[1]))
    return [
        Window(m, end - pd.Timedelta(days=WINDOW_DAYS), end, labels, days, split[m])
        for m, end, labels, days in keep
    ]
