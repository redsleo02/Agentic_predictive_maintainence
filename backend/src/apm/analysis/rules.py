"""Rule-based baseline: thresholds on residual z-scores, as a service engineer would set.

- Mode score = mean of the signed z-scores of the mode's signature signals.
- The mode with the highest score wins; its score maps to probabilities with fixed
  logistic curves (z ≈ 3 → 50 % within 30 days, z ≈ 6 → 50 % within 7 days).
- RUL: extrapolate the score's trend to a failure level of z = 10.

Needs no training data. Probabilities are not calibrated; that is one of the points the
ML model should improve.
"""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd

from apm.analysis.base import SIGNATURES, explain, health_score, signal_deviation

FAILURE_Z = 10.0


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-x))


class RuleBasedAnalyzer:
    name = "rules-v1"

    def fit(self, features: pd.DataFrame, labels: pd.DataFrame) -> RuleBasedAnalyzer:
        return self  # nothing to learn

    def mode_scores(self, features: pd.DataFrame) -> pd.DataFrame:
        scores = {}
        slopes = {}
        for mode, sig in SIGNATURES.items():
            z = np.column_stack([sign * signal_deviation(features, f) for f, sign in sig])
            s = np.column_stack(
                [
                    sign * features.get(f"slope_{f}", pd.Series(np.nan, index=features.index))
                    for f, sign in sig
                ]
            )
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN rows
                scores[mode] = np.nanmean(z, axis=1)
                slopes[mode] = np.nanmean(s, axis=1)
        return pd.DataFrame(scores, index=features.index).fillna(-np.inf), pd.DataFrame(
            slopes, index=features.index
        )

    def predict(self, features: pd.DataFrame, explain_rows: bool = True) -> pd.DataFrame:
        scores, slopes = self.mode_scores(features)
        best = scores.idxmax(axis=1)
        top = scores.max(axis=1).clip(lower=-5).to_numpy()
        slope = np.array([slopes.at[i, m] for i, m in zip(features.index, best, strict=True)])

        p30 = _sigmoid((top - 3.0) / 0.7)
        p7 = _sigmoid((top - 6.0) / 0.9)
        with np.errstate(all="ignore"):
            rul = np.where(
                (top > 2) & (slope > 0.05), np.clip((FAILURE_Z - top) / slope, 0, 120), np.nan
            )
        mode = np.where(top > 2.0, best, "NONE")
        out = pd.DataFrame(
            {
                "p_fail_7d": p7,
                "p_fail_30d": p30,
                "failure_mode": mode,
                "mode_confidence": np.where(top > 2.0, np.clip(top / 6, 0, 1), 0.0),
                "rul_days": rul,
                "health_score": health_score(p30, p7),
            },
            index=features.index,
        )
        if not explain_rows:
            out["explanation"] = None
            return out
        out["explanation"] = [
            explain(features.loc[i], out.at[i, "failure_mode"], out.at[i, "p_fail_30d"],
                    out.at[i, "rul_days"])
            for i in features.index
        ]  # fmt: skip
        return out
