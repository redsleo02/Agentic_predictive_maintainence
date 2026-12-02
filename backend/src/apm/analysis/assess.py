"""Assess the fleet at "now" and store HealthAssessment rows."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.analysis.base import Analyzer
from apm.analysis.data import RunData, load_run_data
from apm.analysis.ml import MLAnalyzer
from apm.analysis.rules import RuleBasedAnalyzer
from apm.db.models import FailureMode, HealthAssessment, Machine, MachineStatus
from apm.pipeline import build_labels

ANALYZERS = {"ml": MLAnalyzer, "rules": RuleBasedAnalyzer}


def predict_fleet(
    data: RunData, as_of: pd.Timestamp, analyzer: str = "ml", explain_rows: bool = True
) -> pd.DataFrame:
    """Assess every machine as of ``as_of`` (start of that day), using only data and
    failure records available before it. One row per machine."""
    as_of = pd.Timestamp(as_of)
    feats = data.features
    model: Analyzer = ANALYZERS[analyzer]()
    labels = build_labels(feats, data.events, known_until=as_of)
    history = (feats["date"] + pd.Timedelta(days=1) <= as_of).to_numpy()
    model.fit(feats[history].reset_index(drop=True), labels[history].reset_index(drop=True))

    last_day = as_of.normalize() - pd.Timedelta(days=1)
    latest = feats[feats["date"] == last_day].reset_index(drop=True)
    pred = model.predict(latest, explain_rows=explain_rows)
    result = pd.concat([latest[["machine_id", "down_now"]], pred], axis=1)
    # Machines stopped by a fault need a corrective repair, not a prediction.
    down = result["down_now"].to_numpy()
    result.loc[down, ["p_fail_7d", "p_fail_30d", "health_score", "rul_days"]] = [1.0, 1.0, 0.0, 0.0]
    result.loc[down, "failure_mode"] = "DOWN"
    result.loc[down, "mode_confidence"] = 0.0
    result.loc[down, "explanation"] = "Machine stopped with a fault: corrective repair needed."
    result.attrs["model_version"] = model.name
    return result


def assess_fleet(
    session: Session, analyzer: str = "ml", data: RunData | None = None
) -> pd.DataFrame:
    """Assess every machine at the simulated "now" and store HealthAssessments."""
    data = data or load_run_data(session)
    now = pd.Timestamp(data.run.reference_date)
    result = predict_fleet(data, now, analyzer)
    model_version = result.attrs["model_version"]

    mode_ids = {fm.code: fm.id for fm in session.scalars(select(FailureMode))}
    for r in result.itertuples():
        machine = session.get(Machine, int(r.machine_id))
        machine.status = MachineStatus.DOWN if r.down_now else MachineStatus.RUNNING
        session.add(HealthAssessment(
            machine_id=int(r.machine_id),
            ts=now.to_pydatetime(),
            health_score=float(r.health_score),
            failure_mode_id=mode_ids.get(r.failure_mode),
            p_failure_7d=float(r.p_fail_7d),
            p_failure_30d=float(r.p_fail_30d),
            rul_days=None if not np.isfinite(r.rul_days) else float(r.rul_days),
            confidence=float(r.mode_confidence),
            explanation=r.explanation,
            model_version=model_version,
        ))  # fmt: skip
    session.flush()
    return result.sort_values(["p_fail_30d", "p_fail_7d"], ascending=False).reset_index(drop=True)
