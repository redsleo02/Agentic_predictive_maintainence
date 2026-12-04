"""Demo mode: the scripted agent drives the real tools without the Claude API."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from apm.agents import MaintenanceAgent, ToolContext
from apm.agents.demo import DEMO_MODEL
from apm.agents.runner import demo_mode
from apm.analysis.data import latest_run
from apm.db import session_scope
from apm.db.models import (
    AgentAction,
    BlackoutWindow,
    Notification,
    PurchaseOrder,
    TechnicianAbsence,
)


@pytest.fixture
def session(pipeline_engine):
    with session_scope(pipeline_engine) as s:
        yield s


@pytest.fixture
def demo_agent(session, monkeypatch):
    monkeypatch.setenv("APM_AGENT_MODE", "demo")
    ctx = ToolContext(session=session, now=latest_run(session).reference_date,
                      planner_time_limit_s=1)  # fmt: skip
    return MaintenanceAgent(ctx)


def test_demo_mode_switch(monkeypatch):
    monkeypatch.delenv("APM_AGENT_MODE", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert demo_mode()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert not demo_mode()
    monkeypatch.setenv("APM_AGENT_MODE", "demo")
    assert demo_mode()
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("APM_AGENT_MODE", "live")
    assert not demo_mode()


def test_weekly_plan(session, demo_agent):
    assert demo_agent.model == DEMO_MODEL
    r = demo_agent.weekly_plan()
    assert r.stop_reason == "end_turn"
    assert r.tool_calls[:5] == ["get_fleet_overview", "get_technicians", "run_planner",
                                "check_parts", "plan_parts_orders"]  # fmt: skip
    drafts = r.tool_calls.count("draft_customer_notification")
    assert drafts == len(session.scalars(select(Notification)).all())
    for section in ("**Situation**", "**Decisions**", "**Needs your approval**", "**Watch**"):
        assert section in r.text
    assert "naive dispatching" in r.text
    # every call is logged, none failed
    actions = session.scalars(select(AgentAction).where(AgentAction.run_id == r.run_id)).all()
    assert len(actions) == len(r.tool_calls) and not any(a.is_error for a in actions)


def test_sick_technician(session, demo_agent):
    r = demo_agent.handle_event("Lea Hoffmann called in sick for Tuesday")
    absence = session.scalars(select(TechnicianAbsence)
                              .where(TechnicianAbsence.reason == "Sick")).one()  # fmt: skip
    now = demo_agent.ctx.now
    tuesday = now.date() + timedelta(days=(1 - now.weekday()) % 7)
    assert absence.technician.name == "Lea Hoffmann" and absence.start.date() == tuesday
    assert r.tool_calls[:3] == ["list_jobs", "add_technician_absence", "run_planner"]
    assert "**What changed**" in r.text


def test_customer_rejects_days(session, demo_agent):
    r = demo_agent.handle_event(
        "Brauerei Talblick rejects Wednesday, they have a big order until Friday"
    )
    w = session.scalars(select(BlackoutWindow)
                        .where(BlackoutWindow.reason.like("%big order%"))).one()  # fmt: skip
    assert w.customer.name == "Brauerei Talblick GmbH"
    assert w.start.strftime("%a") == "Wed" and (w.end - w.start).days == 3  # Wed-Fri
    assert "run_planner" in r.tool_calls


def test_part_delay_proposes_backup_order(session, demo_agent):
    sku = session.scalars(select(PurchaseOrder)).first()  # none yet
    assert sku is None
    r = demo_agent.handle_event("AIR-FILTER-AC-S22 delivery is delayed by two weeks")
    assert r.tool_calls == ["check_parts", "propose_purchase_order"]
    po = session.scalars(select(PurchaseOrder)).one()
    assert po.status.value == "proposed" and "delayed" in po.reason


def test_unknown_event_changes_nothing(session, demo_agent):
    r = demo_agent.handle_event("The coffee machine is broken")
    assert r.tool_calls == ["get_fleet_overview"]
    assert "Nothing was changed" in r.text


def test_questions_are_read_only(session, demo_agent):
    r = demo_agent.ask("Why is machine 12 at the top of the list?")
    assert r.tool_calls == ["get_machine_details", "list_jobs"]
    assert "Machine 12" in r.text
    for q, tool in [("Which parts are low?", "check_parts"),
                    ("Which technician is available?", "get_technicians"),
                    ("How is the fleet doing?", "get_fleet_overview")]:  # fmt: skip
        assert tool in demo_agent.ask(q).tool_calls
