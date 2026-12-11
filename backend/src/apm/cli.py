"""Command line entry point: ``apm <command>``."""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta

from apm.db import create_all, drop_all, get_engine, session_scope
from apm.seed import seed_database


def _this_monday() -> date:
    today = date.today()
    return today - timedelta(days=today.weekday())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="apm", description=__doc__)
    parser.add_argument("--db", help="Database URL (default: $APM_DATABASE_URL or sqlite)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create all tables")
    reset = sub.add_parser("reset-db", help="Drop all tables, recreate them and seed demo data")
    reset.add_argument(
        "--reference-date",
        type=date.fromisoformat,
        default=None,
        help="Anchor date for calendars and machine ages (default: Monday of this week)",
    )
    reset.add_argument("--seed", type=int, default=42, help="Random seed")

    sim = sub.add_parser("simulate", help="Generate synthetic telemetry + ground-truth failures")
    sim.add_argument(
        "--reference-date",
        type=date.fromisoformat,
        default=None,
        help='Simulated "now" (default: Monday of this week)',
    )
    sim.add_argument("--history-days", type=int, default=365)
    sim.add_argument("--lookahead-days", type=int, default=60)
    sim.add_argument("--freq-minutes", type=int, default=60)
    sim.add_argument("--seed", type=int, default=42)
    sim.add_argument("--out-dir", default="data")
    sim.add_argument("--scenario", choices=["pitch"], default=None,
                     help="Add scripted faults for a busy demo week (needs --seed 2)")  # fmt: skip

    ev = sub.add_parser("evaluate", help="Back-test analyzers on the latest simulation run")
    ev.add_argument("--train-days", type=int, default=240, help="Days of history for training")
    ev.add_argument("--report", default=None, help="Write a markdown report to this path")

    ea = sub.add_parser("evaluate-agent", help="Back-test the diagnosis agent (uses Claude)")
    ea.add_argument("--train-days", type=int, default=246, help="Days of history before the test")
    ea.add_argument("--healthy", type=int, default=12, help="Number of healthy machine-weeks")
    ea.add_argument("--limit", type=int, default=None, help="Only ask about the first N cases")
    ea.add_argument("--workers", type=int, default=4, help="Agent runs in parallel")
    ea.add_argument("--dry-run", action="store_true", help="Only list the cases, no Claude calls")
    ea.add_argument("--results", default="../docs/agent-evaluation.json")
    ea.add_argument("--report", default="../docs/agent-evaluation.md")

    ass = sub.add_parser("assess", help="Assess all machines at the simulated 'now'")
    ass.add_argument("--analyzer", choices=["ml", "rules"], default="ml")
    ass.add_argument("--top", type=int, default=10)
    ass.add_argument(
        "--show-truth", action="store_true", help="Compare with simulator ground truth"
    )
    ass.add_argument(
        "--agent",
        action="store_true",
        help="Then let the coordination agent react (diagnoses, priorities, plan; uses Claude)",
    )

    pl = sub.add_parser("plan", help="Prioritise jobs and schedule the week (optimizer vs naive)")
    pl.add_argument("--days", type=int, default=6, help="Planning horizon in days (Mon-Sat)")
    pl.add_argument("--time-limit", type=int, default=10, help="Solver time limit (s)")
    pl.add_argument("--threshold", type=float, default=0.5, help="Min P(fail 30d) for a job")

    bm = sub.add_parser("benchmark", help="Replay past weeks: optimizer vs naive dispatcher")
    bm.add_argument("--weeks", type=int, default=8)
    bm.add_argument("--time-limit", type=int, default=5, help="Solver time limit per week (s)")
    bm.add_argument("--report", default=None, help="Write a markdown report to this path")

    ag = sub.add_parser("agent", help="Maintenance coordination agent (Claude)")
    ag_sub = ag.add_subparsers(dest="agent_command", required=True)
    ag_sub.add_parser("weekly-plan", help="Prepare the week: plan, parts, notifications, briefing")
    ev_p = ag_sub.add_parser("event", help="Handle an event, e.g. a technician calling in sick")
    ev_p.add_argument("text")
    ask_p = ag_sub.add_parser("ask", help="Ask a question (read-only)")
    ask_p.add_argument("text")
    dg_p = ag_sub.add_parser("diagnose", help="Diagnosis agent: read sensors, store diagnoses")
    dg_p.add_argument("machine_ids", type=int, nargs="+")
    log_p = ag_sub.add_parser("log", help="Show the tool calls of an agent run")
    log_p.add_argument("run_id", type=int, nargs="?", help="Default: latest run")
    for p in (ag,):
        p.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh"])
        p.add_argument(
            "--model", default=None, help="Default: $APM_CLAUDE_MODEL or claude-opus-5-5"
        )

    srv = sub.add_parser("serve", help="Run the API and portal (http://localhost:8000)")
    srv.add_argument("--host", default="127.0.0.1")
    srv.add_argument("--port", type=int, default=8000)

    pt = sub.add_parser("parts", help="Spare parts planning")
    pt_sub = pt.add_subparsers(dest="parts_command", required=True)
    pt_sub.add_parser("report", help="Forecast and reorder figures per part")
    pp = pt_sub.add_parser("plan", help="Create purchase orders for parts below reorder point")
    pp.add_argument("--auto-approve-below", type=float, default=500.0, help="CHF; 0 = never")
    tn = sub.add_parser("timenet", help="Export labelled sensor data for TimeNet and OpenTSLM")
    tn.add_argument("--out", default="data/timenet", help="TimeNet registry folder")
    tn.add_argument("--samples", default="data/opentslm", help="OpenTSLM samples folder")

    sp = sub.add_parser("sap", help="Mock SAP integration")
    sp_sub = sp.add_subparsers(dest="sap_command", required=True)
    sync_p = sp_sub.add_parser("sync", help="Push approved orders, receive deliveries, pull stock")
    sync_p.add_argument("--advance-days", type=int, default=0,
                        help="Pretend this many days passed (lets deliveries arrive)")  # fmt: skip

    es = sub.add_parser(
        "evaluate-strategies", help="Closed-loop comparison: reactive vs preventive vs predictive"
    )
    es.add_argument("--weeks", type=int, default=16)
    es.add_argument("--time-limit", type=int, default=3, help="Solver time limit per week (s)")
    es.add_argument("--report", default=None, help="Write the markdown report to this path")
    es.add_argument("--chart", default=None, help="Write the cost chart (PNG) to this path")

    kb = sub.add_parser("kpis", help="Measure the KPIs of the portal's KPI board (a few minutes)")
    kb.add_argument("--out", default=None, help="Default: the file the portal reads")

    args = parser.parse_args(argv)
    engine = get_engine(args.db)
    if args.command not in ("init-db", "reset-db"):
        create_all(engine)  # adds tables/columns of newer versions; existing data untouched

    if args.command == "init-db":
        create_all(engine)
        print(f"Created tables in {engine.url}")
    elif args.command == "reset-db":
        drop_all(engine)
        create_all(engine)
        ref = args.reference_date or _this_monday()
        with session_scope(engine) as session:
            summary = seed_database(session, ref, args.seed)
        print(f"Seeded {engine.url} (reference date {ref}):")
        for field, value in vars(summary).items():
            print(f"  {field:<17} {value}")
    elif args.command == "simulate":
        from apm.simulator import run_fleet

        ref = datetime.combine(args.reference_date or _this_monday(), datetime.min.time())
        with session_scope(engine) as session:
            result = run_fleet(
                session,
                ref,
                history_days=args.history_days,
                lookahead_days=args.lookahead_days,
                freq_minutes=args.freq_minutes,
                seed=args.seed,
                out_dir=args.out_dir,
                scenario=args.scenario,
            )
        events = result.events
        past = [e for e in events if e.failure < ref]
        degrading = [e for e in events if e.onset < ref <= e.failure]
        print(f"Simulation run {result.run.id}: {result.run.start:%Y-%m-%d} .. {ref:%Y-%m-%d}")
        print(f"  telemetry rows    {len(result.telemetry):,} -> {result.run.telemetry_path}")
        print(f"  failures (past)   {len(past)}")
        print(f"  degrading at now  {len(degrading)} (fail within {args.lookahead_days} days)")
    elif args.command == "evaluate-agent":
        _cmd_evaluate_agent(engine, args)
    elif args.command == "evaluate":
        _cmd_evaluate(engine, args)
    elif args.command == "assess":
        _cmd_assess(engine, args)
    elif args.command == "plan":
        _cmd_plan(engine, args)
    elif args.command == "serve":
        import uvicorn

        from apm.api import create_app

        triggers = os.environ.get("APM_AGENT_TRIGGERS", "1").lower() not in ("0", "false", "off")
        uvicorn.run(create_app(engine, agent_triggers=triggers), host=args.host, port=args.port)
    elif args.command == "agent":
        _cmd_agent(engine, args)
    elif args.command == "evaluate-strategies":
        _cmd_strategies(engine, args)
    elif args.command == "kpis":
        _cmd_kpis(engine, args)
    elif args.command == "timenet":
        _cmd_timenet(engine, args)
    elif args.command in ("parts", "sap"):
        _cmd_parts(engine, args)
    elif args.command == "benchmark":
        from pathlib import Path

        from apm.analysis import load_run_data
        from apm.optimizer.benchmark import benchmark_markdown, run_benchmark

        with session_scope(engine) as session:
            data = load_run_data(session)
            results = run_benchmark(session, data, args.weeks, args.time_limit)
        report = benchmark_markdown(results)
        print(report)
        if args.report:
            Path(args.report).write_text(report, encoding="utf-8")
            print(f"Report written to {args.report}")


def _cmd_evaluate(engine, args) -> None:
    from pathlib import Path

    import pandas as pd

    from apm.analysis import MLAnalyzer, RuleBasedAnalyzer, evaluate_analyzer, load_run_data
    from apm.analysis.evaluate import report_markdown

    with session_scope(engine) as session:
        data = load_run_data(session)
        run = data.run
        split = pd.Timestamp(run.start) + pd.Timedelta(days=args.train_days)
        ref, end = pd.Timestamp(run.reference_date), pd.Timestamp(run.lookahead_end)
        results = [
            evaluate_analyzer(a, data.features, data.events, split, ref, end)
            for a in (RuleBasedAnalyzer(), MLAnalyzer())
        ]
    n_test = int((data.features["date"] >= split).sum())
    report = report_markdown(results, split, ref, n_test)
    print(report)
    if args.report:
        Path(args.report).write_text(report + "\n", encoding="utf-8")
        print(f"\nReport written to {args.report}")


def _cmd_evaluate_agent(engine, args) -> None:
    from collections import Counter
    from pathlib import Path

    import pandas as pd

    from apm.agents import evaluation as ev
    from apm.analysis import load_run_data

    model = os.environ.get("APM_CLAUDE_SUBAGENT_MODEL", ev.SUBAGENT_MODEL)
    with session_scope(engine) as session:
        data = load_run_data(session)
        ref = pd.Timestamp(data.run.reference_date)
        start = pd.Timestamp(data.features["date"].min()) + pd.Timedelta(days=args.train_days)
        start += pd.Timedelta(days=(ref - start).days % 7)  # same weekday as "now"
        weeks = ev.machine_weeks(data, start, lambda m: print(m, flush=True))
        cases = ev.select_cases(weeks, args.healthy)
        inputs = {c.case_id: ev.case_input(session, data, c) for c in cases}
    print(pd.crosstab(weeks["kind"], weeks["alarm"]))
    print("cases:", dict(Counter((c.group, "alarm" if c.alarm else "no alarm") for c in cases)))
    if args.dry_run:
        return
    results = Path(args.results)
    answers = ev.load_answers(results, model)

    def on_answer(c, a) -> None:
        answers[c.case_id] = a
        ev.save_results(results, cases, answers, model)  # resumable
        print(f"{len(answers):>3}/{len(cases)} {c.case_id} {c.group}: model "
              f"{c.model_mode if c.alarm else '-'}, agent {a.failure_mode} {a.confidence} "
              f"{a.error or ''}", flush=True)  # fmt: skip

    ev.run_cases(cases[: args.limit], inputs, answers, args.workers, on_answer)
    report = ev.report_markdown(cases, answers, model)
    Path(args.report).write_text(report)
    print("\n" + report)


def _cmd_assess(engine, args) -> None:
    import pandas as pd

    from apm.analysis import assess_fleet, load_run_data

    with session_scope(engine) as session:
        data = load_run_data(session)
        result = assess_fleet(session, args.analyzer, data)
        now = pd.Timestamp(data.run.reference_date)
        ev = data.events
        print(f"Fleet assessment at {now:%Y-%m-%d} ({args.analyzer}); stored "
              f"{len(result)} health assessments.\n")  # fmt: skip
        for r in result.head(args.top).itertuples():
            rul = f"{r.rul_days:5.0f}d" if pd.notna(r.rul_days) else "    -"
            print(f"machine {r.machine_id:>3}  health {r.health_score:5.1f}  "
                  f"P7 {r.p_fail_7d:4.0%}  P30 {r.p_fail_30d:4.0%}  RUL {rul}  "
                  f"{r.failure_mode}")  # fmt: skip
            print(f"             {r.explanation}")
        if args.show_truth:
            truth = ev[(ev.onset < now) & (ev.failure >= now)].sort_values("failure")
            flagged = set(result[(result.p_fail_30d >= 0.5) & ~result.down_now].machine_id)
            down = sorted(result[result.down_now].machine_id)
            print(f"\nMachines down at 'now' (fault reported): {down or 'none'}")
            print("\nGround truth: machines degrading at 'now' (hidden from the analyzer):")
            for e in truth.itertuples():
                days = (e.failure - now) / pd.Timedelta(days=1)
                mark = "flagged" if e.machine_id in flagged else "MISSED"
                print(f"  machine {e.machine_id:>3}  {e.failure_mode:<20} fails in "
                      f"{days:5.1f} days  -> {mark}")  # fmt: skip
            false = flagged - set(truth.machine_id)
            print(f"  flagged without upcoming failure: {sorted(false) or 'none'}")
        at_risk = sorted(result[(result.p_fail_30d >= 0.5) & ~result.down_now].machine_id)
        down = sorted(result[result.down_now].machine_id)

    if args.agent:
        from apm.agents.triggers import AgentTriggers, TriggerEvent

        text = (f"A new fleet health assessment was stored ({args.analyzer} model). Machines at "
                f"risk (30-day failure probability >= 50%): {at_risk or 'none'}. Machines down: "
                f"{down or 'none'}. Get diagnoses where there is no current one, review the "
                "priorities, re-plan the week, handle parts and draft notifications for "
                "changed or new slots.")  # fmt: skip
        print("\nAgent reacting to the assessment (Claude)…")
        run_id = AgentTriggers(engine, enabled=True).run_now(TriggerEvent("assessment", text))
        with session_scope(engine) as session:
            from apm.db.models import AgentRun

            print("\n" + (session.get(AgentRun, run_id).final_text or ""))
        print(f"\n[run {run_id}; details: apm agent log {run_id}]")


def _cmd_plan(engine, args) -> None:
    from apm.analysis.data import latest_run
    from apm.db.models import Technician
    from apm.optimizer import build_problem, naive_plan, score_plan
    from apm.optimizer.record import plan_week

    with session_scope(engine) as session:
        start = latest_run(session).reference_date
        problem = build_problem(session, start, args.days, args.threshold)
        if not problem.jobs:
            print("No jobs: run `apm assess` first (or lower --threshold).")
            return
        problem, optimized, _, _ = plan_week(
            session, start, args.days, args.time_limit, args.threshold
        )
        naive = naive_plan(problem)
        names = {t.id: t.name for t in session.scalars(select_all(Technician))}

    jobs = {j.key: j for j in problem.jobs}
    print(f"Planning week from {start:%a %Y-%m-%d}: {len(problem.jobs)} jobs, "
          f"{len(problem.technicians)} technicians\n")  # fmt: skip
    print("Ranked jobs (priority = risk x breakdown cost x contract weight):")
    for i, j in enumerate(problem.jobs, 1):
        flags = " CODE RED" if j.is_code_red else ""
        flags += f" | parts missing: {', '.join(j.shortages)}" if j.shortages else ""
        print(f"{i:>3}. {j.key:<28} {j.priority_chf:>10,.0f} CHF  {j.customer}{flags}")
    print("\nOptimized schedule:")
    for v in optimized.visits:
        j = jobs[v.job_key]
        when = f"{optimized.at(v.start):%a %d.%m %H:%M}-{optimized.at(v.end):%H:%M}"
        mode = (
            "machine down"
            if j.machine_down
            else (
                "idle window" if j.production_overlap(v.start, v.end) == 0 else "during production"
            )
        )
        approval = " (blackout: needs customer OK)" if v.day in j.blocked_days else ""
        print(f"  {when}  {names[v.tech_id]:<14} {j.key:<28} {mode}{approval}")
    for k in optimized.unscheduled:
        print(f"  not scheduled: {k}")

    a, b = score_plan(problem, optimized), score_plan(problem, naive)
    print(f"\n{'KPI':<40}{'optimized':>14}{'naive':>14}")
    rows = [
        ("Jobs scheduled", lambda s: f"{s.jobs_scheduled}/{s.jobs_total}"),
        ("Priority served (CHF share)", lambda s: f"{s.priority_served:.0%}"),
        ("Code Red scheduled", lambda s: f"{s.code_red_scheduled}/{s.code_red_total}"),
        ("Code Red: hours from Monday 00:00", lambda s: _num(s.code_red_hours_to_start)),
        ("Done before predicted failure", lambda s: _pct(s.before_predicted_failure)),
        ("Predictive jobs in idle windows", lambda s: _pct(s.in_idle_window)),
        ("Production stop for maintenance (h)", lambda s: f"{s.production_stop_h:.1f}"),
        ("Travel (km)", lambda s: f"{s.travel_km:,.0f}"),
        ("Service cost: travel+overtime+Sat (CHF)", lambda s: f"{s.service_cost:,.0f}"),
        ("Production loss (CHF)", lambda s: f"{s.production_loss:,.0f}"),
        ("Risk cost of waiting (CHF)", lambda s: f"{s.waiting_risk_cost:,.0f}"),
        ("Risk cost of unscheduled jobs (CHF)", lambda s: f"{s.unscheduled_risk_cost:,.0f}"),
        ("Total expected cost (CHF)", lambda s: f"{s.total_cost:,.0f}"),
    ]
    for label, fn in rows:
        print(f"{label:<40}{fn(a):>14}{fn(b):>14}")


def _cmd_agent(engine, args) -> None:
    from sqlalchemy import select

    from apm.agents import MaintenanceAgent, ToolContext
    from apm.analysis.data import latest_run
    from apm.db.models import AgentRun

    with session_scope(engine) as session:
        if args.agent_command == "log":
            q = select(AgentRun).order_by(AgentRun.id.desc())
            run = session.get(AgentRun, args.run_id) if args.run_id else session.scalars(q).first()
            if run is None:
                print("No agent runs yet.")
                return
            print(
                f"Run {run.id} ({run.kind}, {run.model}, {run.turns} turns, "
                f"{run.input_tokens:,} in / {run.output_tokens:,} out tokens, {run.stop_reason})"
            )
            for a in run.actions:
                flag = " ERROR" if a.is_error else ""
                print(f"  {a.seq:>2}. {a.tool}({a.input}){flag}")
                print(f"      -> {a.output[:200]}")
            print(f"\n{run.final_text}")
            return
        ctx = ToolContext(session=session, now=latest_run(session).reference_date)
        agent = MaintenanceAgent(ctx, model=args.model, effort=args.effort, checkpoint=True)
        if args.agent_command == "weekly-plan":
            result = agent.weekly_plan()
        elif args.agent_command == "event":
            result = agent.handle_event(args.text)
        elif args.agent_command == "diagnose":
            from apm.agents.prompts import DIAGNOSIS_TASK

            sub = agent.sub_agent()
            if args.model:
                sub.model = args.model
            ids = ", ".join(map(str, args.machine_ids))
            result = sub.run_role("diagnosis", DIAGNOSIS_TASK.format(
                now=ctx.now, machine_ids=ids, focus=""))  # fmt: skip
        else:
            result = agent.ask(args.text)
    print(result.text)
    print(
        f"\n[run {result.run_id}: {result.turns} turns, "
        f"tools: {', '.join(result.tool_calls) or '-'}"
        f"; details: apm agent log {result.run_id}]"
    )


def _cmd_strategies(engine, args) -> None:
    import time
    from pathlib import Path

    from apm.analysis import load_run_data
    from apm.evaluation import evaluate_strategies, strategy_chart, strategy_markdown

    t0 = time.time()

    def progress(k: int, n: int, jobs: int) -> None:
        print(f"  predictive: week {k}/{n} planned ({jobs} jobs, {time.time() - t0:.0f} s)")

    with session_scope(engine) as session:
        data = load_run_data(session)
        results = evaluate_strategies(session, data, args.weeks, args.time_limit, progress)
        session.rollback()  # the evaluation must not leave anything in the database
    report = strategy_markdown(results)
    print(report)
    if args.report:
        Path(args.report).write_text(report, encoding="utf-8")
        print(f"Report written to {args.report}")
    if args.chart:
        ok = strategy_chart(results, args.chart)
        print(f"Chart written to {args.chart}" if ok else "matplotlib missing: no chart")


def _cmd_kpis(engine, args) -> None:
    import json
    from pathlib import Path

    from apm.analysis import load_run_data
    from apm.evaluation.kpis import BOARD_FILE, measure_kpis

    with session_scope(engine) as session:
        board = measure_kpis(session, load_run_data(session))
        session.rollback()  # the evaluation must not leave anything in the database
    out = Path(args.out) if args.out else BOARD_FILE
    out.write_text(json.dumps(board, indent=1) + "\n", encoding="utf-8")
    for k in board["kpis"]:
        print(f"{k['key']:18} today {k['today']}  with Connected Care {k['value']}")
    print(f"KPI board written to {out}")


def _cmd_timenet(engine, args) -> None:
    from pathlib import Path

    try:
        from apm.tslm.export import build_dataset, write_dataset
    except ModuleNotFoundError as e:
        if e.name != "timenet":
            raise
        raise SystemExit("TimeNet is not installed. Run `uv sync --extra timenet`.") from e
    from timenet.reader import TimeFReader

    from apm.tslm.opentslm import write_samples

    with session_scope(engine) as session:
        path = write_dataset(build_dataset(session), Path(args.out))
    # The samples come from the stored dataset, as a training run would read it.
    with TimeFReader.open(path) as reader:
        stats = write_samples(reader.read(), Path(args.samples))

    print(f"TimeNet dataset   {path}")
    print(f"OpenTSLM samples  {args.samples}")
    for split, s in stats.items():
        print(f"\n{split}: {s.windows} windows, {len(s.machines)} machines")
        for label, count in s.labels.most_common():
            print(f"  {label:<20} {count}")


def _cmd_parts(engine, args) -> None:
    from apm.analysis.data import latest_run
    from apm.erp import get_erp, sync_erp
    from apm.parts import inventory_kpis, parts_report, plan_orders

    create_all(engine)
    with session_scope(engine) as session:
        now = latest_run(session).reference_date
        if args.command == "sap":
            summary = sync_erp(session, get_erp(), (now + timedelta(days=args.advance_days)).date())
            print(f"SAP sync ({summary['today']}): {len(summary['pushed'])} requisitions created, "
                  f"{len(summary['received'])} deliveries received, "
                  f"{summary['stock_updates']} stock levels updated")  # fmt: skip
            for p in summary["pushed"]:
                print(f"  -> {p['sap']}: {p['qty']} x {p['sku']}")
            for d in summary["received"]:
                print(f"  <- {d['sap']}: {d['qty']} x {d['sku']} delivered")
        elif args.parts_command == "plan":
            for po in plan_orders(session, now, args.auto_approve_below):
                state = "auto-approved" if po.auto_approved else "needs approval"
                print(f"order {po.id}: {po.quantity} x part {po.part_id} ({state}): {po.reason}")
        else:
            rows = parts_report(session, now)
            print(inventory_kpis(rows))
            print(
                f"{'SKU':<28}{'stock':>6}{'order':>6}{'SS':>7}{'ROP':>7}{'S':>7}"
                "  next 8 weeks demand"
            )
            for r in rows:
                weekly = [sum(v) for v in zip(*r["forecast"].values(), strict=True)]
                flag = " <- order" if r["order_qty"] else ""
                print(f"{r['sku']:<28}{r['stock']:>6}{r['on_order']:>6}{r['safety_stock']:>7.1f}"
                      f"{r['reorder_point']:>7.1f}{r['order_up_to']:>7.1f}  "
                      f"{' '.join(f'{w:.1f}' for w in weekly)}{flag}")  # fmt: skip


def _pct(v: float) -> str:
    return "n/a" if v != v else f"{v:.0%}"


def _num(v: float) -> str:
    return "n/a" if v != v else f"{v:.1f}"


def select_all(model):
    from sqlalchemy import select

    return select(model)


if __name__ == "__main__":
    main()
