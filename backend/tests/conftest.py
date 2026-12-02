from datetime import date

import pytest

from apm.db import create_all, get_engine, session_scope
from apm.seed import seed_database

REFERENCE_DATE = date(2026, 12, 7)


@pytest.fixture
def engine():
    engine = get_engine("sqlite://")
    create_all(engine)
    return engine


@pytest.fixture
def seeded(engine):
    with session_scope(engine) as session:
        summary = seed_database(session, REFERENCE_DATE)
    return engine, summary


@pytest.fixture
def session(seeded):
    engine, _ = seeded
    with session_scope(engine) as s:
        yield s
