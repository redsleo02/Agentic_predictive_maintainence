"""Command line entry point: ``apm <command>``."""

from __future__ import annotations

import argparse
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

    ev = sub.add_parser("evaluate", help="Back-test analyzers on the latest simulation run")
    ev.add_argument("--train-days", type=int, default=240, help="Days of history for training")
    ev.add_argument("--report", default=None, help="Write a markdown report to this path")

    ass = sub.add_parser("assess", help="Assess all machines at the simulated 'now'")
    ass.add_argument("--analyzer", choices=["ml", "rules"], default="ml")
    ass.add_argument("--top", type=int, default=10)
    ass.add_argument(
        "--show-truth", action="store_true", help="Compare with simulator ground truth"
    )

    args = parser.parse_args(argv)
    engine = get_engine(args.db)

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
            )
        events = result.events
        past = [e for e in events if e.failure < ref]
        degrading = [e for e in events if e.onset < ref <= e.failure]
        print(f"Simulation run {result.run.id}: {result.run.start:%Y-%m-%d} .. {ref:%Y-%m-%d}")
        print(f"  telemetry rows    {len(result.telemetry):,} -> {result.run.telemetry_path}")
        print(f"  failures (past)   {len(past)}")
        print(f"  degrading at now  {len(degrading)} (fail within {args.lookahead_days} days)")
    elif args.command == "evaluate":
        _cmd_evaluate(engine, args)
    elif args.command == "assess":
        _cmd_assess(engine, args)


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


if __name__ == "__main__":
    main()
