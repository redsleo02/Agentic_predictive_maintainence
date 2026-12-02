"""Engine and session handling.

The database is configured with ``APM_DATABASE_URL``. Default: a local SQLite file,
so the prototype runs with no setup. Use Postgres in production, e.g.
``postgresql+psycopg://user:pass@localhost/apm``.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from apm.db.models import Base

DEFAULT_DATABASE_URL = "sqlite:///apm.db"


def get_engine(url: str | None = None, echo: bool = False) -> Engine:
    url = url or os.environ.get("APM_DATABASE_URL", DEFAULT_DATABASE_URL)
    engine = create_engine(url, echo=echo)
    if engine.dialect.name == "sqlite":
        # SQLite ignores foreign keys unless enabled per connection.
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # pragma: no cover - trivial
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


def create_all(engine: Engine) -> None:
    Base.metadata.create_all(engine)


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
