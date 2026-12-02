"""Command line entry point: ``apm <command>``."""

from __future__ import annotations

import argparse
from datetime import date, timedelta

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


if __name__ == "__main__":
    main()
