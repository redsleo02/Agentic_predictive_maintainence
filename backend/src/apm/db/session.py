"""Engine and session handling.

The database is configured with ``APM_DATABASE_URL``. Default: a local SQLite file,
so the prototype runs with no setup. Use Postgres in production, e.g.
``postgresql+psycopg://user:pass@localhost/apm``.
"""

from __future__ import annotations

import enum
import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, inspect, literal, text
from sqlalchemy.orm import Session, sessionmaker

from apm.db.models import Base

DEFAULT_DATABASE_URL = "sqlite:///apm.db"


def get_engine(url: str | None = None, echo: bool = False) -> Engine:
    url = url or os.environ.get("APM_DATABASE_URL", DEFAULT_DATABASE_URL)
    # SQLite allows one writer at a time: wait for it instead of failing after 5 s.
    args = {"timeout": 30} if url.startswith("sqlite") else {}
    engine = create_engine(url, echo=echo, connect_args=args)
    if engine.dialect.name == "sqlite":
        # SQLite ignores foreign keys unless enabled per connection.
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - trivial
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def create_all(engine: Engine) -> None:
    """Create missing tables, and add columns that newer versions introduced.

    A lightweight migration for a prototype: only *adds* columns (with their default), never
    changes or drops anything. A production system would use Alembic.
    """
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)


def _sql_default(col, dialect) -> str | None:
    default = col.default.arg if col.default is not None else None
    if default is None or callable(default):
        return None
    if isinstance(default, enum.Enum):
        default = default.value
    return literal(default).compile(dialect=dialect, compile_kwargs={"literal_binds": True}).string


def _add_missing_columns(engine: Engine) -> None:
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl = f'ALTER TABLE {table.name} ADD COLUMN "{col.name}" ' + col.type.compile(
                    engine.dialect
                )
                default = _sql_default(col, engine.dialect)
                if default is not None:
                    ddl += f" DEFAULT {default}"
                conn.execute(text(ddl))


def drop_all(engine: Engine) -> None:
    Base.metadata.drop_all(engine)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
