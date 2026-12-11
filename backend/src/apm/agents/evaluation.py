"""Back-test the diagnosis agent: ML model alone vs. model plus agent.

The agent is asked about past machine-weeks whose outcome the simulator knows. It runs
exactly as in production (same prompt, task and tools, one machine per run), but every tool
is rebuilt "as of" the case's date: the ML model is trained only on records before it and
the telemetry is cut off there. Nothing about the evaluation or the truth reaches the agent.

How the answers count, as an alarm filter (the agent is only asked about model alarms):

- failure mode NONE  -> the alarm is dismissed
- anything else      -> the alarm stays (UNCLEAR too: when in doubt, send the technician)
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.agents.prompts import DIAGNOSIS_SYSTEM_PROMPT, DIAGNOSIS_TASK
from apm.agents.runner import SUBAGENT_MODEL, MaintenanceAgent
from apm.agents.tools import (
    DIAGNOSIS_TOOLS,
    FAILURE_CODES,
    TOOLS_BY_NAME,
    Tool,
    ToolContext,
    ToolError,
)
from apm.analysis.assess import predict_fleet
from apm.analysis.data import RunData
from apm.analysis.telemetry import load_telemetry, sensor_history
from apm.db import create_all, get_engine, session_scope
from apm.db.models import FailureMode, Machine
from apm.pipeline import MachineInfo

ALARM = 0.5  # P(failure within 30 days) at which the model raises an alarm
HORIZON_DAYS = 30


@dataclass
class Case:
    case_id: str
    group: str  # fault | false_alarm | healthy
    machine_id: int
    as_of: str
    # model
    alarm: bool
    p_fail_7d: float
    p_fail_30d: float
    model_mode: str
    rul_days: float | None
    health: float
    explanation: str
    # truth (never shown to the agent)
    true_modes: list[str]
    days_to_failure: float | None


@dataclass
class Answer:
    case_id: str
    failure_mode: str | None
    confidence: str | None = None
    agrees_with_model: bool | None = None
    summary: str = ""
    evidence: list[str] = field(default_factory=list)
    recommended_action: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None

    @property
    def says_fault(self) -> bool:
        """Keeps or raises an alarm. A failed run keeps the model's alarm."""
        return self.failure_mode != "NONE"


# --------------------------------------------------------------------------- cases


def truth_at(events: pd.DataFrame, machine_id: int, t: pd.Timestamp) -> dict:
    """What is really going on in the machine at ``t``."""
    ev = events[(events["machine_id"] == machine_id) & (events["failure"] > t)]
    soon = ev[ev["failure"] <= t + pd.Timedelta(days=HORIZON_DAYS)]
    ongoing = ev[ev["onset"] <= t].sort_values("failure")
    if ongoing.empty:
        # A fault that has not started yet cannot be seen: neither fault nor healthy.
        return {"kind": "unseen" if len(soon) else "none", "modes": [], "days": None, "event": None}
    first = ongoing.iloc[0]
    days = (first["failure"] - t) / pd.Timedelta(days=1)
    return {
        "kind": "fault" if days <= HORIZON_DAYS else "early",
        "modes": sorted(set(ongoing["failure_mode"])),
        "days": round(float(days), 1),
        "event": int(first.name),
    }


def machine_weeks(
    data: RunData, start: pd.Timestamp, progress: Callable[[str], None] = lambda _: None
) -> pd.DataFrame:
    """Model output and truth for every running machine on every Monday since ``start``."""
    frames = []
    for d in pd.date_range(start, pd.Timestamp(data.run.reference_date), freq="7D"):
        progress(f"model as of {d:%Y-%m-%d}")
        frames.append(predict_fleet(data, d).assign(t=d))
    weeks = pd.concat(frames, ignore_index=True)
    truth = [truth_at(data.events, int(r.machine_id), r.t) for r in weeks.itertuples()]
    weeks = pd.concat([weeks, pd.DataFrame(truth, index=weeks.index)], axis=1)
    weeks = weeks[~weeks["down_now"]].reset_index(drop=True)
    weeks["alarm"] = weeks["p_fail_30d"] >= ALARM
    return weeks


def select_cases(weeks: pd.DataFrame, healthy: int = 12, seed: int = 0) -> list[Case]:
    """One random week per real fault, every false alarm, and some quiet healthy weeks."""
    rng = np.random.default_rng(seed)
    faults = weeks[weeks["kind"] == "fault"]
    picked = [
        (g, "fault")
        for _, w in faults.groupby("event")
        for g in [w.iloc[int(rng.integers(len(w)))]]
    ]
    none = weeks[weeks["kind"] == "none"]
    picked += [(r, "false_alarm") for _, r in none[none["alarm"]].iterrows()]
    quiet = none[~none["alarm"]]
    idx = rng.choice(len(quiet), size=min(healthy, len(quiet)), replace=False)
    picked += [(quiet.iloc[int(i)], "healthy") for i in sorted(idx)]
    return [
        Case(
            case_id=f"m{int(r['machine_id'])}-{r['t']:%Y-%m-%d}",
            group=group,
            machine_id=int(r["machine_id"]),
            as_of=f"{r['t']:%Y-%m-%d}",
            alarm=bool(r["alarm"]),
            p_fail_7d=round(float(r["p_fail_7d"]), 2),
            p_fail_30d=round(float(r["p_fail_30d"]), 2),
            model_mode=str(r["failure_mode"]),
            rul_days=None if pd.isna(r["rul_days"]) else round(float(r["rul_days"]), 1),
            health=float(r["health_score"]),
            explanation=str(r["explanation"]),
            true_modes=list(r["modes"]),
            days_to_failure=None if pd.isna(r["days"]) else float(r["days"]),
        )
        for r, group in picked
    ]


# --------------------------------------------------------------------------- agent run


@dataclass(frozen=True)
class CaseInput:
    """Everything the tools may reveal, frozen so that cases can run in parallel."""

    details: dict
    info: MachineInfo
    telemetry: pd.DataFrame  # this machine, before the case's date


def case_input(session: Session, data: RunData, case: Case) -> CaseInput:
    m = session.get(Machine, case.machine_id)
    tel = load_telemetry(data.run.telemetry_path)
    tel = tel[(tel["machine_id"] == m.id) & (tel["ts"] < pd.Timestamp(case.as_of))]
    modes = {fm.code: fm.name for fm in session.scalars(select(FailureMode))}
    c = m.site.customer
    details = {
        "machine_id": m.id,
        "serial": m.serial,
        "model": m.model.name,
        "status": "running",
        "annual_fee_chf": m.annual_fee_chf,
        "criticality": m.criticality,
        "running_hours": round(float(tel["running_hours"].max())),
        "installed": str(m.install_date),
        "usage_pattern": m.usage_schedule.pattern,
        "site": {"city": m.site.city, "name": m.site.name},
        "customer": {
            "name": c.name,
            "industry": c.industry,
            "contract_tier": c.contract_tier.value,
            "annual_contract_value_chf": c.annual_contract_value_chf,
            "sla_response_hours": c.sla_response_hours,
            "downtime_cost_chf_per_h": c.downtime_cost_chf_per_h,
        },
        "assessment": {
            "health": case.health,
            "p_fail_7d": case.p_fail_7d,
            "p_fail_30d": case.p_fail_30d,
            "likely_failure": modes.get(case.model_mode),
            "rul_days": case.rul_days,
            "explanation": case.explanation,
            "model": "ml-hgb-v1",
        },
        "agent_diagnosis": None,
        "upcoming_blackouts": [],
        "jobs": [],
    }
    return CaseInput(details, next(i for i in data.machines if i.machine_id == m.id), tel)


def case_tools(case: Case, given: CaseInput, saved: dict) -> list[Tool]:
    """The production diagnosis tools, answering as of the case's date."""

    def check(machine_id: int) -> None:
        if machine_id != case.machine_id:
            raise ToolError(f"Machine {machine_id} is not part of this task")

    def details(ctx: ToolContext, machine_id: int) -> dict:
        check(machine_id)
        return given.details

    def history(ctx: ToolContext, machine_id: int, days: int) -> dict:
        check(machine_id)
        days = max(7, min(int(days), 45))
        return sensor_history(given.telemetry, given.info, pd.Timestamp(case.as_of), days)

    def service(ctx: ToolContext, machine_id: int) -> dict:
        check(machine_id)
        d = given.details
        # As in production, where no past service jobs are recorded yet.
        return {"machine_id": machine_id, "running_hours": d["running_hours"],
                "service_interval_h": given.info.service_interval_h,
                "installed": d["installed"], "completed_jobs": [], "previous_diagnoses": [],
                "note": "No completed service jobs recorded in the system yet."}  # fmt: skip

    def save(ctx: ToolContext, machine_id: int, **diagnosis) -> dict:
        check(machine_id)
        if diagnosis["failure_mode"] not in FAILURE_CODES:
            raise ToolError(f"failure_mode must be one of {FAILURE_CODES}")
        saved.update(diagnosis)
        return {"saved": True, "machine_id": machine_id}

    fns = {
        "get_machine_details": details,
        "get_sensor_history": history,
        "get_service_history": service,
        "save_diagnosis": save,
    }
    production = [TOOLS_BY_NAME["get_machine_details"], *DIAGNOSIS_TOOLS]
    return [Tool(t.name, t.description, t.properties, fns[t.name], t.writes) for t in production]


def run_case(
    case: Case, given: CaseInput, client: Any = None, model: str = SUBAGENT_MODEL
) -> Answer:
    saved: dict = {}
    engine = get_engine("sqlite://")  # the run log stays out of the portal's database
    create_all(engine)
    now = datetime.fromisoformat(case.as_of)
    try:
        with session_scope(engine) as s:
            agent = MaintenanceAgent(
                ToolContext(session=s, now=now),
                client=client,
                model=model,
                effort="low",
                max_turns=20,
            )
            task = DIAGNOSIS_TASK.format(now=now, machine_ids=case.machine_id, focus="")
            result = agent.run(
                "diagnosis",
                task,
                case_tools(case, given, saved),
                system=DIAGNOSIS_SYSTEM_PROMPT,
                role="diagnosis",
            )
            from apm.db.models import AgentRun

            run = s.get(AgentRun, result.run_id)
            tokens = run.input_tokens, run.output_tokens
    except Exception as e:
        return Answer(case.case_id, None, error=f"{type(e).__name__}: {e}"[:300])
    finally:
        engine.dispose()
    if not saved:
        return Answer(case.case_id, None, error="no diagnosis saved", input_tokens=tokens[0],
                      output_tokens=tokens[1])  # fmt: skip
    return Answer(
        case.case_id,
        saved["failure_mode"],
        saved["confidence"],
        saved["agrees_with_model"],
        saved["summary"],
        list(saved["evidence"]),
        saved["recommended_action"],
        *tokens,
    )


def run_cases(
    cases: list[Case],
    inputs: dict[str, CaseInput],
    done: dict[str, Answer],
    workers: int = 4,
    on_answer: Callable[[Case, Answer], None] = lambda c, a: None,
) -> dict[str, Answer]:
    """Ask the agent about all cases that have no answer yet."""
    answers = {k: a for k, a in done.items() if a.error is None}
    todo = [c for c in cases if c.case_id not in answers]
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(run_case, c, inputs[c.case_id]): c for c in todo}
        for f in as_completed(futures):
            answers[futures[f].case_id] = f.result()
            on_answer(futures[f], f.result())
    return answers


# --------------------------------------------------------------------------- scoring


def wilson(k: int, n: int) -> tuple[float, float]:
    """95 % confidence interval of a share."""
    if n == 0:
        return 0.0, 1.0
    z, p = 1.96, k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def score(cases: list[Case], answers: dict[str, Answer]) -> dict:
    pairs = [(c, answers[c.case_id]) for c in cases if c.case_id in answers]
    alarms = [(c, a) for c, a in pairs if c.alarm]
    real = [(c, a) for c, a in alarms if c.group == "fault"]
    false = [(c, a) for c, a in alarms if c.group == "false_alarm"]
    missed = [(c, a) for c, a in pairs if c.group == "fault" and not c.alarm]
    healthy = [(c, a) for c, a in pairs if c.group == "healthy"]

    def n(items, test) -> int:
        return sum(bool(test(c, a)) for c, a in items)

    def right(c: Case, a: Answer) -> bool:
        return a.says_fault if c.group == "fault" else not a.says_fault

    conf = {}
    for level in ("low", "medium", "high"):
        items = [(c, a) for c, a in pairs if a.confidence == level]
        conf[level] = {"cases": len(items), "right": n(items, right)}
    return {
        "cases": len(pairs),
        "errors": n(pairs, lambda c, a: a.error),
        "real_alarms": len(real),
        "real_alarms_kept": n(real, lambda c, a: a.says_fault),
        "false_alarms": len(false),
        "false_alarms_dismissed": n(false, lambda c, a: not a.says_fault),
        "missed_by_model": len(missed),
        "missed_found_by_agent": n(
            missed, lambda c, a: a.failure_mode not in (None, "NONE", "UNCLEAR")
        ),
        "healthy": len(healthy),
        "healthy_confirmed": n(healthy, lambda c, a: a.failure_mode == "NONE"),
        "mode_right_model": n(real, lambda c, a: c.model_mode in c.true_modes),
        "mode_right_agent": n(real, lambda c, a: a.failure_mode in c.true_modes),
        "unclear": n(pairs, lambda c, a: a.failure_mode == "UNCLEAR"),
        "confidence": conf,
        # Cheap alternative on the same cases: the model alone with a stricter threshold.
        "thresholds": {
            f"{t:.2f}": {
                "real_alarms_kept": n(real, lambda c, a, t=t: c.p_fail_30d >= t),
                "false_alarms_dismissed": n(false, lambda c, a, t=t: c.p_fail_30d < t),
            }
            for t in (0.55, 0.6, 0.65, 0.7, 0.75, 0.8)
        },
        "input_tokens": sum(a.input_tokens for _, a in pairs),
        "output_tokens": sum(a.output_tokens for _, a in pairs),
    }


def _share(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{k} of {n} ({k / n:.0%}; 95 % interval {lo:.0%}-{hi:.0%})"


def report_markdown(cases: list[Case], answers: dict[str, Answer], model: str) -> str:
    r = score(cases, answers)
    alarms, kept = r["real_alarms"] + r["false_alarms"], r["real_alarms_kept"]
    left = r["false_alarms"] - r["false_alarms_dismissed"]
    prec = lambda a, b: f"{a / (a + b):.0%}" if a + b else "n/a"  # noqa: E731
    lines = [
        "# Diagnosis agent: back-test",
        "",
        f"{r['cases']} past machine-weeks, agent model `{model}`. Cases were chosen before the "
        "agent ran: one random week per real fault, every false alarm of the model, and "
        "randomly drawn healthy weeks.",
        "",
        "| | Model alone | Model + agent |",
        "|---|---|---|",
        f"| Alarms on these cases | {alarms} | {kept + left} |",
        f"| Real faults among the alarms | {r['real_alarms']} | {kept} |",
        f"| False alarms | {r['false_alarms']} | {left} |",
        f"| Alarms that are right | {prec(r['real_alarms'], r['false_alarms'])} "
        f"| {prec(kept, left)} |",
        f"| Right failure mode (real alarms) | {r['mode_right_model']} | {r['mode_right_agent']} |",
        "",
        f"- False alarms dismissed: {_share(r['false_alarms_dismissed'], r['false_alarms'])}",
        f"- Real faults wrongly dismissed: {_share(r['real_alarms'] - kept, r['real_alarms'])}",
        f"- Faults the model missed, found by the agent: "
        f"{_share(r['missed_found_by_agent'], r['missed_by_model'])}",
        f"- Healthy machines confirmed healthy: {_share(r['healthy_confirmed'], r['healthy'])}",
        f"- Answers 'unclear': {r['unclear']}; failed runs: {r['errors']}",
        f"- Tokens: {r['input_tokens']:,} in, {r['output_tokens']:,} out",
        "",
        "## Is the agent better than a stricter threshold?",
        "",
        "| | Real alarms kept | False alarms dismissed |",
        "|---|---|---|",
        f"| Agent | {kept} of {r['real_alarms']} "
        f"| {r['false_alarms_dismissed']} of {r['false_alarms']} |",
    ]
    for t, v in r["thresholds"].items():
        lines.append(f"| Model, P30 >= {t} | {v['real_alarms_kept']} of {r['real_alarms']} "
                     f"| {v['false_alarms_dismissed']} of {r['false_alarms']} |")  # fmt: skip
    lines += ["", "## Does confidence mean anything?", "", "| Confidence | Cases | Right |",
              "|---|---|---|"]  # fmt: skip
    lines += [f"| {k} | {v['cases']} | {v['right']} |" for k, v in r["confidence"].items()]
    lines += ["", "## Cases", "", "| Case | Truth | Model | Agent | Confidence |",
              "|---|---|---|---|---|"]  # fmt: skip
    for c in cases:
        a = answers.get(c.case_id)
        truth = (f"{'/'.join(c.true_modes)}, fails in {c.days_to_failure:.0f} d"
                 if c.group == "fault" else "healthy")  # fmt: skip
        mdl = f"{c.model_mode} {c.p_fail_30d:.0%}" if c.alarm else f"no alarm ({c.p_fail_30d:.0%})"
        ans = "-" if a is None else a.failure_mode or f"error: {a.error}"
        lines.append(f"| {c.case_id} | {truth} | {mdl} | {ans} | {a and a.confidence or '-'} |")
    lines += [
        "",
        "## Limits",
        "",
        "- Simulated data from one random seed. The agent's prompt describes the same fault "
        "signatures the simulator uses, so real machines will be harder.",
        "- Few cases, so the intervals are wide. The group sizes are not the real mix of weeks.",
        "- Faults that start later or fail more than 30 days ahead are left out.",
        "",
    ]
    return "\n".join(lines)


def save_results(path: Path, cases: list[Case], answers: dict[str, Answer], model: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "model": model,
        "summary": score(cases, answers),
        "cases": [asdict(c) for c in cases],
        "answers": [asdict(a) for a in answers.values()],
    }, indent=1, ensure_ascii=False))  # fmt: skip


def load_answers(path: Path, model: str) -> dict[str, Answer]:
    if not path.exists():
        return {}
    d = json.loads(path.read_text())
    return {a["case_id"]: Answer(**a) for a in d["answers"]} if d["model"] == model else {}
