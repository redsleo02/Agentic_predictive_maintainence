"""Agent tests with a scripted fake Claude client (no API calls)."""

import json
import shutil
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from apm.agents import READ_ONLY_TOOLS, TOOLS, MaintenanceAgent, ToolContext
from apm.analysis import assess_fleet, load_run_data
from apm.analysis.data import latest_run
from apm.db import create_all, get_engine, session_scope
from apm.db.models import (
    AgentRun,
    JobStatus,
    MaintenanceJob,
    Notification,
    NotificationStatus,
    OrderStatus,
    PurchaseOrder,
)
from apm.seed import seed_database
from apm.simulator import run_fleet

REF = datetime(2026, 12, 7)


# --------------------------------------------------------------------------- fake client


def text(t):
    return SimpleNamespace(type="text", text=t)


def tool(name, **inp):
    tool.n = getattr(tool, "n", 0) + 1
    return SimpleNamespace(type="tool_use", id=f"toolu_{tool.n}", name=name, input=inp)


def reply(*blocks, stop=None):
    stop = stop or ("tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")
    usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)  # fmt: skip
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage)


class FakeClient:
    """Returns scripted responses; a step may be a function of the session for dynamic ids."""

    def __init__(self, session, steps):
        self.session, self.steps, self.calls = session, list(steps), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        # Snapshot: the agent keeps appending to the same messages list.
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        step = self.steps.pop(0)
        return step(self.session) if callable(step) else step

    def tool_results(self, call_index):
        """tool_result blocks sent with request ``call_index``."""
        last = self.calls[call_index]["messages"][-1]
        return [b for b in last["content"] if isinstance(b, dict) and b["type"] == "tool_result"]


# --------------------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def base_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("agents") / "base.db"
    engine = get_engine(f"sqlite:///{path}")
    create_all(engine)
    with session_scope(engine) as s:
        seed_database(s, REF.date())
        run_fleet(s, REF, history_days=200, lookahead_days=45, out_dir=path.parent)
    with session_scope(engine) as s:
        assess_fleet(s, "ml", load_run_data(s))
    engine.dispose()
    return path


@pytest.fixture
def session(base_db, tmp_path):
    path = tmp_path / "test.db"
    shutil.copy(base_db, path)
    engine = get_engine(f"sqlite:///{path}")
    with session_scope(engine) as s:
        yield s
    engine.dispose()


def agent(session, steps):
    ctx = ToolContext(session=session, now=latest_run(session).reference_date,
                      planner_time_limit_s=1)  # fmt: skip
    client = FakeClient(session, steps)
    return MaintenanceAgent(ctx, client=client), client


# --------------------------------------------------------------------------- tests


def test_tool_schemas_are_strict_and_complete():
    names = [t.name for t in TOOLS]
    assert len(names) == len(set(names))
    for t in TOOLS:
        schema = t.schema()
        assert schema["strict"] is True
        assert schema["input_schema"]["additionalProperties"] is False
        assert set(schema["input_schema"]["required"]) == set(t.properties)
        assert len(t.description) > 30
    assert not any(t.writes for t in READ_ONLY_TOOLS)
    assert {"run_planner", "propose_purchase_order"} <= {t.name for t in TOOLS if t.writes}


def first_scheduled(session):
    return session.scalars(
        select(MaintenanceJob).where(MaintenanceJob.status == JobStatus.SCHEDULED)
    ).first()


def test_weekly_plan_flow(session):
    steps = [
        reply(text("Let me look at the fleet."), tool("get_fleet_overview")),
        reply(tool("run_planner")),
        reply(tool("check_parts", sku=None), tool("get_technicians")),
        lambda s: reply(
            tool(
                "draft_customer_notification",
                job_id=first_scheduled(s).id,
                message="We would like to replace a worn part.",
            )
        ),  # fmt: skip
        reply(text("**Situation** All good.")),
    ]
    a, client = agent(session, steps)
    result = a.weekly_plan()

    assert result.stop_reason == "end_turn"
    assert result.text == "**Situation** All good."
    assert result.tool_calls == ["get_fleet_overview", "run_planner", "check_parts",
                                 "get_technicians", "draft_customer_notification"]  # fmt: skip

    # Request shape: model, fallback, effort, caching, strict tools, static system prompt.
    req = client.calls[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["fallbacks"] == "default" and req["betas"] == ["server-side-fallback-2026-07-01"]
    assert req["output_config"] == {"effort": "medium"}
    assert req["cache_control"] == {"type": "ephemeral"}
    assert "2026" not in req["system"]  # date lives in the task, keeping the prompt cacheable
    assert len(req["tools"]) == len(TOOLS)

    # Parallel tool calls answered in one user message, results are JSON.
    results = client.tool_results(3)
    assert len(results) == 2 and not any(r["is_error"] for r in results)
    assert "parts" in json.loads(results[0]["content"])

    # Full assistant content is passed back (append-only history).
    assert client.calls[1]["messages"][1]["content"][0].text == "Let me look at the fleet."

    run = session.get(AgentRun, result.run_id)
    assert run.kind == "weekly_plan" and run.turns == 5 and run.input_tokens == 500
    assert [x.tool for x in run.actions] == result.tool_calls
    draft = session.scalars(select(Notification)).one()
    assert draft.status == NotificationStatus.PENDING
    assert {"machine", "affected_part", "urgency", "slot", "message"} <= set(draft.payload)


def test_tool_errors_are_reported_to_the_agent(session):
    steps = [
        reply(
            tool(
                "add_technician_absence",
                technician_name="Nobody",
                start_date="2026-12-08",
                end_date="2026-12-09",
                reason="sick",
            )
        ),  # fmt: skip
        reply(tool("get_machine_details", machine_id=9999)),
        reply(text("Could not find them.")),
    ]
    a, client = agent(session, steps)
    result = a.handle_event("Nobody is sick")
    assert result.stop_reason == "end_turn"
    assert client.tool_results(1)[0]["is_error"] is True
    assert "No technician matches" in client.tool_results(1)[0]["content"]
    assert client.tool_results(2)[0]["is_error"] is True
    assert all(x.is_error for x in session.get(AgentRun, result.run_id).actions)


def test_ask_mode_is_read_only(session):
    steps = [reply(tool("run_planner")), reply(text("I can't change the plan here."))]
    a, client = agent(session, steps)
    a.ask("Re-plan everything please")
    offered = {t["name"] for t in client.calls[0]["tools"]}
    assert "run_planner" not in offered and "get_fleet_overview" in offered
    res = client.tool_results(1)[0]
    assert res["is_error"] and "not permitted" in res["content"]
    assert session.scalars(select(MaintenanceJob)).first() is None  # nothing planned


def test_sick_technician_is_replanned(session):
    a, _ = agent(session, [reply(tool("run_planner")), reply(text("planned"))])
    a.weekly_plan()
    job = first_scheduled(session)
    assert job is not None, "expected at least one scheduled job"
    tech_name = job.technician_id
    from apm.db.models import Technician

    name = session.get(Technician, tech_name).name
    day = job.scheduled_start.date().isoformat()
    steps = [
        reply(
            tool(
                "add_technician_absence",
                technician_name=name.split()[0],
                start_date=day,
                end_date=day,
                reason="sick",
            )
        ),  # fmt: skip
        reply(tool("run_planner")),
        reply(text("Re-planned without them.")),
    ]
    a, client = agent(session, steps)
    result = a.handle_event(f"{name} called in sick on {day}")
    assert result.tool_calls == ["add_technician_absence", "run_planner"]
    for j in session.scalars(
        select(MaintenanceJob).where(MaintenanceJob.technician_id == tech_name)
    ):
        assert j.scheduled_start.date().isoformat() != day


def test_purchase_order_proposal_and_parts_check(session):
    steps = [
        reply(
            tool(
                "propose_purchase_order",
                sku="AIR-FILTER-AC-S45",
                quantity=5,
                reason="restore reorder point",
            )
        ),  # fmt: skip
        reply(tool("check_parts", sku="AIR-FILTER-AC-S45")),
        reply(text("Proposed.")),
    ]
    a, client = agent(session, steps)
    a.handle_event("Air filters for S45 are running low")
    po = session.scalars(select(PurchaseOrder)).one()
    assert po.status == OrderStatus.PROPOSED and po.quantity == 5
    parts = json.loads(client.tool_results(2)[0]["content"])["parts"]
    assert parts[0]["on_order"] == 5


def test_replan_replaces_notification_drafts(session):
    steps = [
        reply(tool("run_planner")),
        lambda s: reply(
            tool("draft_customer_notification", job_id=first_scheduled(s).id, message="Hello")
        ),  # fmt: skip
        reply(tool("run_planner")),
        reply(text("done")),
    ]
    a, _ = agent(session, steps)
    a.weekly_plan()
    assert session.scalars(select(Notification)).all() == []


def test_refusal_and_turn_limit(session):
    a, _ = agent(session, [reply(text(""), stop="refusal")])
    r = a.ask("something")
    assert r.stop_reason == "refusal" and "declined" in r.text

    a, _ = agent(session, [reply(tool("get_fleet_overview")) for _ in range(3)])
    a.max_turns = 3
    r = a.ask("loop forever")
    assert r.stop_reason == "max_turns" and "turn limit" in r.text
