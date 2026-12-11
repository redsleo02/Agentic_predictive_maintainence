from datetime import date, datetime, timedelta

import pytest

from apm.db import session_scope
from apm.seed import seed_database
from apm.simulator import FailureEvent, load_specs, run_fleet
from apm.simulator.scenario import SCENARIOS, apply_scenario

REF = datetime(2026, 12, 7)
PITCH = SCENARIOS["pitch"]


@pytest.fixture
def specs(engine):
    with session_scope(engine) as s:
        seed_database(s, date(2026, 12, 7), PITCH.seed)
        return {spec.machine_id: spec for spec in load_specs(s)}


def test_pitch_faults_are_visible_now(specs):
    """Every scripted fault fits its machine and is developing or down at 'now'."""
    for f in PITCH.faults:
        (event,) = apply_scenario(PITCH, specs[f.machine_id], [], REF)
        assert event.onset < REF < event.restored
    down = {f.machine_id for f in PITCH.faults if f.fails_in_days < 0}
    assert down == {12}


def test_scripted_fault_replaces_overlapping_random_fault(specs):
    day = timedelta(days=1)
    old = FailureEvent(12, "INLET_VALVE_LEAK", REF - 100 * day, REF - 90 * day, REF - 89 * day)
    clash = FailureEvent(12, "INLET_VALVE_LEAK", REF - 8 * day, REF + 5 * day, REF + 6 * day)
    events = apply_scenario(PITCH, specs[12], [old, clash], REF)
    assert old in events and clash not in events and len(events) == 2
    # other machines keep their random faults
    assert apply_scenario(PITCH, specs[1], [old], REF) == [old]


def test_scenario_needs_its_fleet(session, tmp_path):
    with pytest.raises(ValueError, match="seed 2"):
        run_fleet(session, REF, history_days=7, seed=42, out_dir=tmp_path, scenario="pitch")
