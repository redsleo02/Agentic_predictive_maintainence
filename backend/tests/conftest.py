import shutil
from datetime import date, datetime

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


PIPELINE_REF = datetime(2026, 12, 7)


@pytest.fixture(scope="session")
def pipeline_db(tmp_path_factory):
    """Seeded, simulated (200 days) and assessed database file, built once per test run."""
    from apm.analysis import assess_fleet, load_run_data
    from apm.simulator import run_fleet

    path = tmp_path_factory.mktemp("pipeline") / "base.db"
    engine = get_engine(f"sqlite:///{path}")
    create_all(engine)
    with session_scope(engine) as s:
        seed_database(s, PIPELINE_REF.date())
        run_fleet(s, PIPELINE_REF, history_days=200, lookahead_days=45, out_dir=path.parent)
    with session_scope(engine) as s:
        assess_fleet(s, "ml", load_run_data(s))
    engine.dispose()
    return path


@pytest.fixture
def pipeline_engine(pipeline_db, tmp_path):
    """A private copy of the prepared database for one test."""
    path = tmp_path / "test.db"
    shutil.copy(pipeline_db, path)
    engine = get_engine(f"sqlite:///{path}")
    yield engine
    engine.dispose()
