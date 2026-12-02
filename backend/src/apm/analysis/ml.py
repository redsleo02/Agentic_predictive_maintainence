"""ML analyzer: gradient-boosted trees on the daily health features.

Four models, all scikit-learn ``HistGradientBoosting*`` (fast, handle missing values):

- binary classifiers for failure within 7 and 30 days,
- multi-class classifier for the failure mode (trained on degrading machine-days),
- regressor for remaining useful life in days (trained on degrading machine-days,
  on a log scale).

Rows where the machine is broken down, or whose label horizon is not yet observed, are
left out of training.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

from apm.analysis.base import explain, health_score
from apm.pipeline import feature_columns


def _clf(seed: int) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        max_iter=200, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0,
        random_state=seed,
    )  # fmt: skip


class MLAnalyzer:
    name = "ml-hgb-v1"

    def __init__(self, seed: int = 0):
        self.seed = seed
        self.cols = feature_columns()

    def fit(self, features: pd.DataFrame, labels: pd.DataFrame) -> MLAnalyzer:
        x = features[self.cols]
        usable = ~labels["down"].to_numpy()
        self.horizon_models = {}
        for h in (7, 30):
            ok = usable & labels[f"label_known_{h}d"].to_numpy()
            y = labels[f"fail_{h}d"].to_numpy()[ok]
            if y.sum() == 0:
                raise ValueError(f"No failures within {h} days in training data")
            self.horizon_models[h] = _clf(self.seed).fit(x[ok], y)

        degrading = usable & (labels["failure_mode"] != "NONE").to_numpy()
        self.mode_model = _clf(self.seed).fit(x[degrading], labels["failure_mode"][degrading])
        rul = labels["rul_days"].to_numpy()[degrading]
        self.rul_model = HistGradientBoostingRegressor(
            max_iter=200, learning_rate=0.05, random_state=self.seed
        ).fit(x[degrading], np.log1p(rul))
        return self

    def predict(self, features: pd.DataFrame, explain_rows: bool = True) -> pd.DataFrame:
        x = features[self.cols]
        p7 = self.horizon_models[7].predict_proba(x)[:, 1]
        p30 = self.horizon_models[30].predict_proba(x)[:, 1]
        p7 = np.minimum(p7, p30)  # failing in 7 days implies failing in 30
        mode_p = self.mode_model.predict_proba(x)
        classes = self.mode_model.classes_
        mode = classes[mode_p.argmax(axis=1)]
        conf = mode_p.max(axis=1)
        rul = np.expm1(self.rul_model.predict(x))
        at_risk = p30 >= 0.2
        out = pd.DataFrame(
            {
                "p_fail_7d": p7,
                "p_fail_30d": p30,
                "failure_mode": np.where(at_risk, mode, "NONE"),
                "mode_confidence": np.where(at_risk, conf, 0.0),
                "rul_days": np.where(at_risk, np.clip(rul, 0, 120), np.nan),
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
