from sqlalchemy import func, select

from apm.catalog import applicable_failure_modes, required_parts
from apm.db import create_all, get_engine, session_scope
from apm.db.models import (
    BlackoutWindow,
    Customer,
    FailureMode,
    Machine,
    MachineModel,
    Part,
    Skill,
    Technician,
)
from apm.seed import seed_database, weekly_operating_hours
from apm.seed.fleet import USAGE_PATTERNS
from apm.seed.reference import SIGNALS
from tests.conftest import REFERENCE_DATE


def test_summary_counts(seeded):
    _, summary = seeded
    assert summary.customers == 10
    assert summary.machines == 50
    assert summary.technicians == 4
    assert summary.failure_modes == 8
    assert summary.parts == 33


def test_counts_match_database(session):
    assert session.scalar(select(func.count(Machine.id))) == 50
    assert session.scalar(select(func.count(Customer.id))) == 10
    assert session.scalar(select(func.count(Part.id))) == 33


def test_seeding_is_deterministic():
    def snapshot():
        engine = get_engine("sqlite://")
        create_all(engine)
        with session_scope(engine) as s:
            seed_database(s, REFERENCE_DATE, rng_seed=7)
            return [
                (m.serial, m.model.code, m.running_hours, m.criticality)
                for m in s.scalars(select(Machine).order_by(Machine.id))
            ]

    assert snapshot() == snapshot()


def test_every_machine_has_schedule_and_site(session):
    for m in session.scalars(select(Machine)):
        assert m.usage_schedule is not None
        assert m.site.customer is not None
        assert m.install_date < REFERENCE_DATE


def test_every_customer_has_a_critical_machine(session):
    for c in session.scalars(select(Customer)):
        machines = [m for s in c.sites for m in s.machines]
        assert any(m.criticality == 3 for m in machines), c.name


def test_every_failure_mode_skill_is_covered_by_a_technician(session):
    covered = {s for t in session.scalars(select(Technician)) for s in t.skills}
    assert covered == {s.value for s in Skill}


def test_failure_mode_signals_exist(session):
    for fm in session.scalars(select(FailureMode)):
        assert set(fm.affected_signals) <= SIGNALS.keys(), fm.code


def test_parts_resolve_per_model(session):
    models = {m.code: m for m in session.scalars(select(MachineModel))}
    modes = {fm.code: fm for fm in session.scalars(select(FailureMode))}

    parts = required_parts(session, models["AC-S45"], modes["OIL_DEGRADATION"])
    assert {(p.sku, q) for p, q in parts} == {("OIL-FILTER-AC-S45", 1), ("LUB-OI-5L", 4)}

    # Oil-free machines use gear oil and have no oil separator or dryer.
    of = models["AC-OF37"]
    parts = required_parts(session, of, modes["OIL_DEGRADATION"])
    assert "LUB-OF-5L" in {p.sku for p, _ in parts}
    applicable = {fm.code for fm in applicable_failure_modes(session, of)}
    assert "OIL_SEPARATOR_CLOG" not in applicable
    assert "DRYER_FAILURE" not in applicable
    assert "BEARING_WEAR" in applicable


def test_every_model_has_failure_modes(session):
    for model in session.scalars(select(MachineModel)):
        assert len(applicable_failure_modes(session, model)) >= 5, model.code


def test_stock_levels_are_consistent(session):
    for p in session.scalars(select(Part)):
        assert p.stock_qty >= p.safety_stock > 0
        assert p.reorder_point > p.safety_stock
        assert p.compatible_models


def test_blackout_windows(session):
    windows = session.scalars(select(BlackoutWindow)).all()
    assert len(windows) == 5
    for w in windows:
        assert w.end > w.start
        if w.site is not None:
            assert w.site.customer_id == w.customer_id
    assert any(w.site is not None for w in windows)


def test_weekly_operating_hours():
    assert weekly_operating_hours(USAGE_PATTERNS["one_shift"]) == 40
    assert weekly_operating_hours(USAGE_PATTERNS["two_shift_sat"]) == 88
    assert weekly_operating_hours(USAGE_PATTERNS["continuous"]) == 168


def test_contract_mix_matches_business_case_year_3(session):
    from apm import business_case as bc
    from apm.db.models import ServiceContract

    machines = session.scalars(select(Machine)).all()
    aaas = [m for m in machines if m.service_contract == ServiceContract.AIR_AS_A_SERVICE]
    assert len(aaas) == round(50 * bc.AAAS_SHARE_OF_CONNECTED) == 6
    assert all((REFERENCE_DATE - m.install_date).days <= 3 * 365 for m in aaas)
    total = sum(c.annual_contract_value_chf for c in session.scalars(select(Customer)))
    assert total == 44 * bc.CONNECTED_CARE_FEE + 6 * bc.AIR_AS_A_SERVICE_FEE
