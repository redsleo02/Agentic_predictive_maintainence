"""Back-test analyzers against simulator ground truth with a time split.

- **Train**: machine-days before the split date; labels only from failures before it.
- **Test**: machine-days from the split date to the reference date ("now"); labels from
  all ground truth (incl. failures after "now", up to the look-ahead end).

Metrics:
- Day level, per horizon (7 / 30 days): ROC-AUC, PR-AUC, Brier score, precision and recall
  at the alarm threshold.
- Failure mode accuracy on correctly raised alarms of degrading machines.
- RUL mean absolute error on degrading machine-days that are ≤ 30 days from failure.
- Event level: share of test failures with an alarm before failure, lead time, and
  false-alarm days per machine-month.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from apm.analysis.base import Analyzer
from apm.pipeline import HORIZONS, build_labels

ALARM_THRESHOLD = 0.5


@dataclass
class EvalResult:
    analyzer: str
    day_metrics: dict[int, dict[str, float]]
    mode_accuracy: float
    rul_mae_days: float
    detection_rate: float
    detection_rate_3d: float
    median_lead_days: float
    false_alarm_days_per_machine_month: float
    per_mode: pd.DataFrame = field(repr=False)
    events: pd.DataFrame = field(repr=False)


def split_frames(features: pd.DataFrame, events: pd.DataFrame, split, lookahead_end):
    train_lab = build_labels(features, events, known_until=split)
    test_lab = build_labels(features, events, known_until=lookahead_end)
    t = features["date"] + pd.Timedelta(days=1)
    train = (t <= split).to_numpy()
    test = (features["date"] >= split).to_numpy() & ~test_lab["down"].to_numpy()
    return train, test, train_lab, test_lab


def evaluate_analyzer(
    analyzer: Analyzer,
    features: pd.DataFrame,
    events: pd.DataFrame,
    split: pd.Timestamp,
    reference_date: pd.Timestamp,
    lookahead_end: pd.Timestamp,
) -> EvalResult:
    train, test, train_lab, test_lab = split_frames(features, events, split, lookahead_end)
    analyzer.fit(features[train].reset_index(drop=True), train_lab[train].reset_index(drop=True))
    pred = analyzer.predict(features[test].reset_index(drop=True), explain_rows=False)
    lab = test_lab[test].reset_index(drop=True)
    feat = features[test].reset_index(drop=True)

    day_metrics = {}
    for h in HORIZONS:
        y = lab[f"fail_{h}d"].to_numpy()
        p = pred[f"p_fail_{h}d"].to_numpy()
        alarm = p >= ALARM_THRESHOLD
        tp = (alarm & (y == 1)).sum()
        day_metrics[h] = {
            "base_rate": float(y.mean()),
            "roc_auc": float(roc_auc_score(y, p)) if 0 < y.sum() < len(y) else np.nan,
            "pr_auc": float(average_precision_score(y, p)) if y.sum() else np.nan,
            "brier": float(brier_score_loss(y, p)),
            "precision": float(tp / alarm.sum()) if alarm.sum() else np.nan,
            "recall": float(tp / y.sum()) if y.sum() else np.nan,
        }

    alarm30 = pred["p_fail_30d"].to_numpy() >= ALARM_THRESHOLD
    degrading = (lab["failure_mode"] != "NONE").to_numpy()
    hit = alarm30 & degrading
    mode_acc = float((pred["failure_mode"][hit] == lab["failure_mode"][hit]).mean())
    near = degrading & (lab["rul_days"].to_numpy() <= 30) & np.isfinite(pred["rul_days"])
    rul_mae = float(np.mean(np.abs(pred["rul_days"][near] - lab["rul_days"][near])))

    # --- event level ------------------------------------------------------------
    t = feat["date"] + pd.Timedelta(days=1)
    rows = []
    test_events = events[
        (events["failure"] >= split + timedelta(days=14)) & (events["failure"] < reference_date)
    ]
    for e in test_events.itertuples():
        w = (
            (feat["machine_id"] == e.machine_id)
            & (t >= e.failure - timedelta(days=30))
            & (t < e.failure)
            & alarm30
        )
        first = t[w].min() if w.any() else pd.NaT
        lead = (e.failure - first) / pd.Timedelta(days=1) if w.any() else np.nan
        rows.append(dict(machine_id=e.machine_id, failure_mode=e.failure_mode,
                         failure=e.failure, detected=bool(w.any()), lead_days=lead))  # fmt: skip
    ev = pd.DataFrame(rows, columns=["machine_id", "failure_mode", "failure", "detected",
                                     "lead_days"])  # fmt: skip
    false_alarm = alarm30 & (lab["fail_30d"].to_numpy() == 0) & ~degrading
    machine_months = len(feat) / 30
    per_mode = (
        ev.groupby("failure_mode")
        .agg(
            failures=("detected", "size"),
            detected=("detected", "sum"),
            median_lead_days=("lead_days", "median"),
        )  # fmt: skip
        .reset_index()
    )
    return EvalResult(
        analyzer=analyzer.name,
        day_metrics=day_metrics,
        mode_accuracy=mode_acc,
        rul_mae_days=rul_mae,
        detection_rate=float(ev["detected"].mean()) if len(ev) else np.nan,
        detection_rate_3d=float((ev["lead_days"] >= 3).mean()) if len(ev) else np.nan,
        median_lead_days=float(ev["lead_days"].median()) if len(ev) else np.nan,
        false_alarm_days_per_machine_month=float(false_alarm.sum() / machine_months),
        per_mode=per_mode,
        events=ev,
    )


def _f(v: float, pct: bool = False) -> str:
    if v is None or not np.isfinite(v):
        return "n/a"
    return f"{100 * v:.0f} %" if pct else f"{v:.2f}"


def report_markdown(results: list[EvalResult], split, reference_date, n_test_days: int) -> str:
    lines = [
        "# Phase 2: prediction back-test",
        "",
        f"Train: data before **{split:%Y-%m-%d}**. Test: {split:%Y-%m-%d} to "
        f"{reference_date:%Y-%m-%d} ({n_test_days:,} machine-days). "
        f"Alarm = P(failure within 30 days) ≥ {ALARM_THRESHOLD:.0%}.",
        "",
        "## Summary",
        "",
        "| Metric | " + " | ".join(r.analyzer for r in results) + " |",
        "|---|" + "---|" * len(results),
    ]

    def row(name, fn):
        lines.append(f"| {name} | " + " | ".join(fn(r) for r in results) + " |")

    row("Failures detected before they happen", lambda r: _f(r.detection_rate, True))
    row("… at least 3 days ahead (time to schedule)", lambda r: _f(r.detection_rate_3d, True))
    row("Median warning lead time (days)", lambda r: _f(r.median_lead_days))
    row("False-alarm days per machine-month", lambda r: _f(r.false_alarm_days_per_machine_month))
    row("Failure mode correct (on alarms)", lambda r: _f(r.mode_accuracy, True))
    row("RUL error, MAE (days, last 30 days)", lambda r: _f(r.rul_mae_days))
    for h in HORIZONS:
        row(f"{h}-day: ROC-AUC", lambda r, h=h: _f(r.day_metrics[h]["roc_auc"]))
        row(f"{h}-day: PR-AUC", lambda r, h=h: _f(r.day_metrics[h]["pr_auc"]))
        row(f"{h}-day: precision / recall",
            lambda r, h=h: f"{_f(r.day_metrics[h]['precision'], True)} / "
                           f"{_f(r.day_metrics[h]['recall'], True)}")  # fmt: skip
        row(f"{h}-day: Brier score (lower is better)", lambda r, h=h: _f(r.day_metrics[h]["brier"]))
    base = results[0].day_metrics
    lines += [
        "",
        f"Base rates: {base[7]['base_rate']:.1%} of test machine-days are ≤ 7 days before a "
        f"failure, {base[30]['base_rate']:.1%} are ≤ 30 days before one.",
        "",
        "## Detection per failure mode",
        "",
    ]
    for r in results:
        lines += [f"**{r.analyzer}**", "", "| Failure mode | Failures | Detected | Median lead "
                  "(days) |", "|---|---|---|---|"]  # fmt: skip
        for p in r.per_mode.itertuples():
            lines.append(f"| {p.failure_mode} | {p.failures} | {p.detected} | "
                         f"{_f(p.median_lead_days)} |")  # fmt: skip
        lines.append("")
    lines += [
        "## How to read this",
        "",
        "- **Event level vs day level.** Nearly every failure gets an alarm before it happens, "
        "but day-level 30-day recall is lower: early in a degradation the symptoms are still "
        "below the noise, so the first days of each 30-day window are missed. The alarm comes "
        "later, still with enough lead time to schedule the job.",
        "- **Rules vs ML.** The rule baseline raises fewer false alarms but warns later and is "
        "worse at naming the failure mode and estimating RUL. Its probabilities are fixed "
        "curves, not learned. The ML model trades more false-alarm days for earlier warnings.",
        "- **Hard cases.** Lubricant degradation and cooler fouling move the same signals "
        "(oil and discharge temperature); cooler fouling depends more on ambient temperature, "
        "which is the only thing that separates them.",
        "- **Limitations.** Synthetic data built on the same engineering assumptions as the "
        "features, so results are optimistic compared to real fleets. Few test failures per "
        "mode, one random seed. Next: repeat over several seeds, compare TimesNet, add "
        "OpenTSLM explanations.",
        "",
    ]
    return "\n".join(lines)
