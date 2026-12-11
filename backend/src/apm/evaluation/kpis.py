"""The seven measured KPIs of the portal's KPI board, with a 30-day trend.

- Availability, breakdowns, lost production, service cost and false alarms come from the
  closed-loop evaluation (16 weeks): "today" is the reactive strategy (repair after
  breakdown), "value" the predictive strategy. The trend is the same KPI over the 30 days up
  to each of the last 30 days.
- Warning time comes from the prediction back-test: days between the first alarm and the
  failure. Trend: median over the failures of the preceding 30 days.
- Plan cost comes from the planner benchmark (8 weeks). Trend: the preceding 4 weeks.

Run it on the standard fleet, not on the demo week (`apm simulate --scenario pitch`): the
closed loop does not know the scripted faults and would count visits for them as false alarms.
The measurement takes a few minutes, so `apm kpis` stores the result in ``BOARD_FILE``.
Recurring revenue and EBIT margin need company-wide financials and are not measured here.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy.orm import Session

from apm.analysis import MLAnalyzer, RunData, evaluate_analyzer
from apm.evaluation.closed_loop import FleetSim, StrategyResult, account, evaluate_strategies
from apm.optimizer.benchmark import run_benchmark

BOARD_FILE = Path(__file__).with_name("kpi_board.json")
WINDOW = timedelta(days=30)
TREND_DAYS = 30
TRAIN_DAYS = 240  # same split as `apm evaluate`


def strategy_kpis(r: StrategyResult, days: float, machines: int) -> dict[str, float | None]:
    per_year = 364 / days / machines
    lost = r.costs.get("production_loss_breakdowns", 0) + r.costs.get("production_loss_planned", 0)
    return {
        "availability": r.availability,
        "breakdowns": r.breakdowns * per_year,
        "lost_production": lost * per_year,
        "service_cost": r.service_cost * per_year,
        "false_alarms": r.visits_without_finding / r.visits if r.visits else None,
    }


def rolling(fs: FleetSim, r: StrategyResult, end: datetime) -> list[dict[str, float | None]]:
    """The KPIs over the 30 days up to each of the last ``TREND_DAYS`` days."""
    out = []
    for back in range(TREND_DAYS, -1, -1):
        b = end - timedelta(days=back)
        res = account(r.name, fs, *r.ledger, b - WINDOW, b)
        out.append(strategy_kpis(res, WINDOW.days, len(fs.machines)))
    return out


def measure_kpis(session: Session, data: RunData, weeks: int = 16, time_limit_s: int = 3) -> dict:
    run = data.run
    ref = pd.Timestamp(run.reference_date)
    end = ref.to_pydatetime()
    n = len(data.machines)

    results = {r.name: r for r in evaluate_strategies(session, data, weeks, time_limit_s)}
    before, after = results["reactive"], results["predictive"]
    days = weeks * 7
    today, value = strategy_kpis(before, days, n), strategy_kpis(after, days, n)
    fs = FleetSim(session, data)
    roll = rolling(fs, after, end)
    dates = [str((end - timedelta(days=k)).date()) for k in range(TREND_DAYS, -1, -1)]

    split = pd.Timestamp(run.start) + pd.Timedelta(days=TRAIN_DAYS)
    backtest = evaluate_analyzer(
        MLAnalyzer(), data.features, data.events, split, ref, pd.Timestamp(run.lookahead_end)
    )
    ev = backtest.events
    lead = []
    for d in dates:
        day = pd.Timestamp(d)
        w = ev[(ev.failure >= day - WINDOW) & (ev.failure < day)].lead_days.dropna()
        lead.append(float(w.median()) if len(w) else None)

    bench = run_benchmark(session, data, 8)

    def change(rows) -> float:
        opt = sum(w.scores["optimized"].total_cost for w in rows)
        naive = sum(w.scores["naive"].total_cost for w in rows)
        return opt / naive - 1

    last = [bench[i - 3 : i + 1] for i in range(3, len(bench))]

    def kpi(key, group, better, now, before=None, trend=None, x=None, **extra) -> dict:
        def rnd(v):
            return None if v is None or not math.isfinite(v) else round(v, 5)

        return {"key": key, "group": group, "better": better, "value": rnd(now),
                "today": rnd(before), "trend": [rnd(v) for v in trend], "dates": x or dates,
                **extra}  # fmt: skip

    def strat(key, group, better, with_today=True, **extra) -> dict:
        return kpi(key, group, better, value[key], today[key] if with_today else None,
                   [p[key] for p in roll], **extra)  # fmt: skip

    return {
        "as_of": str(ref.date()),
        "machines": n,
        "weeks": weeks,
        "kpis": [
            strat("availability", "customer", "up"),
            strat("breakdowns", "customer", "down",
                  counts=[before.breakdowns, after.breakdowns]),
            strat("lost_production", "customer", "down"),
            strat("service_cost", "aerocomp", "down"),
            kpi("warning_time", "agent", "up", backtest.median_lead_days, None, lead,
                share_3d=round(backtest.detection_rate_3d, 4), failures=len(ev)),
            strat("false_alarms", "agent", "down", False,
                  counts=[after.visits_without_finding, after.visits]),
            kpi("plan_cost", "agent", "down", change(bench), None, [change(w) for w in last],
                [str((w[-1].monday + pd.Timedelta(days=7)).date()) for w in last],
                weeks=len(bench)),
        ],
    }  # fmt: skip
