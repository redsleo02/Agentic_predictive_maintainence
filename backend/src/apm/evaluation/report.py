"""Markdown report and chart for the strategy comparison."""

from __future__ import annotations

from pathlib import Path

from apm.evaluation.closed_loop import StrategyResult

LABELS = {"reactive": "Reactive (repair after breakdown)",
          "preventive": "Preventive (fixed service intervals)",
          "predictive": "Predictive (this system)"}  # fmt: skip
COLORS = {"reactive": "#257de0", "preventive": "#f47230", "predictive": "#00b894"}
COST_ROWS = [
    ("production_loss_breakdowns", "Lost production: breakdowns"),
    ("production_loss_planned", "Lost production: planned stops"),
    ("emergency_callouts", "Emergency call-outs"),
    ("repair_labour", "Breakdown repair labour (overtime rate)"),
    ("planned_labour", "Planned maintenance labour"),
    ("travel", "Travel"),
    ("overtime", "Overtime (planned)"),
    ("saturday_premium", "Saturday premiums"),
    ("parts", "Spare parts"),
]


def _chf(v: float) -> str:
    return f"{v:,.0f} CHF"


def _saving_pct(base: StrategyResult, r: StrategyResult) -> float:
    return 100 * (1 - r.total_cost / base.total_cost) if base.total_cost else 0.0


def strategy_markdown(
    results: list[StrategyResult], extra_notes: list[str] | None = None, n_machines: int = 50
) -> str:
    by = {r.name: r for r in results}
    base = by.get("reactive", results[0])
    weeks = results[0].weeks
    year = 52 / weeks
    lines = [
        "# Phase 8: end-to-end evaluation of maintenance strategies",
        "",
        f"Closed-loop simulation over **{weeks} weeks** of the simulated fleet (50 compressors, "
        "10 customers, 4 technicians). All strategies face the same machines and the same "
        "developing failures; they differ only in the maintenance they do. See "
        "`backend/src/apm/evaluation/closed_loop.py` for the exact rules and cost model.",
        "",
        "![Cumulative cost by strategy](img-strategy-comparison.png)",
        "",
        "## Results",
        "",
        "| | " + " | ".join(LABELS[r.name] for r in results) + " |",
        "|---|" + "---|" * len(results),
    ]

    def row(label: str, fn) -> None:
        lines.append(f"| {label} | " + " | ".join(fn(r) for r in results) + " |")

    row("Breakdowns", lambda r: str(r.breakdowns))
    row("Breakdowns prevented", lambda r: str(r.prevented))
    row("Planned visits", lambda r: str(r.visits))
    row(
        "… found and fixed the predicted fault",
        lambda r: str(r.visits - r.visits_without_finding - r.visits_wrong_diagnosis),
    )
    row(
        "… found a different developing fault (inspection checklist)",
        lambda r: str(r.visits_wrong_diagnosis),
    )
    row("… no developing fault (false alarm)", lambda r: str(r.visits_without_finding))
    row("Unplanned downtime (operating hours)", lambda r: f"{r.unplanned_downtime_h:,.0f} h")
    row("**Availability** (machine uptime)", lambda r: f"**{100 * r.availability:.2f} %**")
    row("Planned stops during operation", lambda r: f"{r.planned_stop_h:,.0f} h")
    row("Technician hours", lambda r: f"{r.technician_h:,.0f} h")
    for key, label in COST_ROWS:
        if any(r.costs.get(key) for r in results):
            row(label, lambda r, key=key: _chf(r.costs.get(key, 0.0)))
    row("**Service cost** (all except lost production)", lambda r: f"**{_chf(r.service_cost)}**")
    row("**Total cost**", lambda r: f"**{_chf(r.total_cost)}**")
    row(
        "Saving vs reactive",
        lambda r: (
            "–"
            if r is base
            else f"{_chf(base.total_cost - r.total_cost)} ({_saving_pct(base, r):.0f} %)"
        ),
    )
    row("Saving vs reactive, per year", lambda r: "–" if r is base else
        _chf((base.total_cost - r.total_cost) * year))  # fmt: skip

    pred, prev = by.get("predictive"), by.get("preventive")
    lines += ["", "## What this means for the KPIs", ""]
    if pred:
        cust_base = base.costs.get("production_loss_breakdowns", 0) + base.costs.get(
            "production_loss_planned", 0
        )
        cust_pred = pred.costs.get("production_loss_breakdowns", 0) + pred.costs.get(
            "production_loss_planned", 0
        )
        svc_change = 100 * (pred.service_cost / base.service_cost - 1) if base.service_cost else 0
        lines += [
            f"- **Machine uptime:** availability {100 * base.availability:.2f} % (reactive) → "
            f"{100 * pred.availability:.2f} % (predictive); unplanned downtime "
            f"{base.unplanned_downtime_h:,.0f} h → {pred.unplanned_downtime_h:,.0f} h of "
            f"customer operating time; {base.breakdowns} → {pred.breakdowns} breakdowns.",
            f"- **Service cost (AeroComp):** {_chf(base.service_cost)} → "
            f"{_chf(pred.service_cost)} ({svc_change:+.0f} %). Emergency call-outs, overtime "
            "repairs and consequential damage are replaced by planned visits during working "
            f"hours (technician hours {base.technician_h:,.0f} h → {pred.technician_h:,.0f} h).",
            f"- **Value for customers:** lost production (breakdowns + planned stops) "
            f"{_chf(cust_base)} → {_chf(cust_pred)} in {weeks} weeks, about "
            f"{_chf((cust_base - cust_pred) * year)} per year for this fleet.",
            (
                f"- **EBIT (AeroComp):** the service organisation's own cost falls by "
                f"{-svc_change:.0f} %, which raises the margin of every service contract. "
                if svc_change < -5
                else "- **EBIT (AeroComp):** the service organisation's own cost stays about "
                "the same. "
            )
            + "On top, the contract model can capture part of the customer value: uptime "
            "guarantees without penalty risk, outcome-based fees or a higher Connected Care "
            "price.",
            f"- **Per machine and year** (input for the business case): service cost "
            f"{_chf(base.service_cost / n_machines * year)} → "
            f"{_chf(pred.service_cost / n_machines * year)}, breakdowns "
            f"{base.breakdowns / n_machines * year:.2f} → "
            f"{pred.breakdowns / n_machines * year:.2f}, "
            f"customers' lost production {_chf(cust_base / n_machines * year)} → "
            f"{_chf(cust_pred / n_machines * year)}.",
            "- **Recurring revenue:** not simulated. The uptime difference is the argument for "
            "selling and renewing Connected Care subscriptions.",
        ]
    if prev and pred:
        lines.append(
            f"- **Compared with fixed intervals:** interval service prevented {prev.prevented} "
            f"breakdowns with {prev.visits} visits; the predictive strategy prevented "
            f"{pred.prevented} with {pred.visits} visits, because it covers all failure modes "
            "and goes where a fault is developing."
        )
    if pred and pred.visits:
        lines.append(
            f"- **Where the predictive strategy loses money:** "
            f"{pred.visits_without_finding} of {pred.visits} visits found no developing fault "
            "(false alarms). A higher alarm threshold for 24/7 plants, where every stop is "
            "expensive, is the main lever left."
        )
    lines += [
        "",
        "## Limitations",
        "",
        "- Synthetic data: the simulator and the features are built on the same engineering "
        "assumptions, so the predictive strategy has an easier task than on a real fleet.",
        "- One simulated fleet; results vary from fleet to fleet (the README compares four).",
        "- Corrective repairs after a breakdown follow the same rule in all strategies; the "
        "scheduler could also speed those up.",
        "- Spare part availability is not a constraint here (stock is assumed sufficient).",
        "- Failure events in the simulator do not depend on the time since the last service, so "
        "fixed-interval service only helps when it happens to coincide with a developing fault. "
        "On real fleets interval service also delays wear-out; the preventive result is "
        "therefore pessimistic.",
        "- Breakdown repairs take 1.6x the labour and 3x the parts of the same repair done "
        "early (troubleshooting and consequential damage), in line with the rule of thumb that "
        "unplanned repairs cost 3-5x planned ones. With equal repair costs the service cost "
        "saving would be smaller; the uptime gain would be the same.",
        "- The ML model is trained once before the evaluation window and not retrained.",
        *(extra_notes or []),
        "",
    ]
    return "\n".join(lines)


def strategy_chart(results: list[StrategyResult], path: Path | str) -> bool:
    """Cumulative total cost per week. Returns False if matplotlib is not installed."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    text, text2, grid = "#191919", "#666666", "#e7e7e7"
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=200)
    ends = []
    for r in results:
        cum, total = [0.0], 0.0
        for w in r.weekly_cost:
            total += w
            cum.append(total / 1000)
        ax.plot(range(len(cum)), cum, color=COLORS[r.name], lw=2, solid_capstyle="round",
                label=LABELS[r.name])  # fmt: skip
        ax.plot(len(cum) - 1, cum[-1], "o", color=COLORS[r.name], ms=6, mec="white", mew=2)
        ends.append([cum[-1], cum[-1], len(cum) - 1])
    # End labels: keep at least ~5 % of the axis apart so close values stay readable.
    top = max(e[0] for e in ends) or 1.0
    gap = 0.05 * top
    ends.sort(key=lambda e: e[0])
    for k in range(1, len(ends)):
        if ends[k][1] - ends[k - 1][1] < gap:
            ends[k][1] = ends[k - 1][1] + gap
    for value, label_y, x in ends:
        ax.annotate(f"{value:,.0f}k CHF", (x, value), xytext=(x + 0.35, label_y),
                    textcoords="data", va="center", color=text, fontsize=9)  # fmt: skip
    ax.set_xlabel("Week of the evaluation", color=text2)
    ax.set_ylabel("Cumulative cost (thousand CHF)", color=text2)
    ax.grid(axis="y", color=grid, lw=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#c2c2c2")
    ax.tick_params(colors=text2)
    ax.legend(frameon=False, loc="upper left", fontsize=9, labelcolor=text2)
    ax.set_title("Total cost incl. customers' lost production, by maintenance strategy",
                 loc="left", color=text, fontsize=11)  # fmt: skip
    from matplotlib.ticker import FuncFormatter, MultipleLocator

    weeks = len(results[0].weekly_cost)
    ax.set_xlim(0, weeks + weeks * 0.14)  # room for the end labels
    ax.xaxis.set_major_locator(MultipleLocator(2 if weeks > 8 else 1))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0f}" if v <= weeks else ""))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.0f}"))
    fig.tight_layout()
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return True
