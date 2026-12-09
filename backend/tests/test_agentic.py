"""Step-1 agentic features: diagnosis, priority adjustments, delegation, triggers, chat."""


import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from apm.agents import SUBAGENT_MODEL, ToolContext, ToolError
from apm.agents.customer_chat import forward_request_to_dispatcher, my_machine, my_machines
from apm.agents.tools import (
    adjust_priority,
    get_fleet_overview,
    get_sensor_history,
    get_service_history,
    save_diagnosis,
)
from apm.agents.triggers import AgentTriggers, TriggerEvent
from apm.analysis.data import latest_run
from apm.api import create_app
from apm.db import session_scope
from apm.db.models import (
    AgentDiagnosis,
    AgentRun,
    Customer,
    DispatcherRequest,
    Machine,
    PriorityAdjustment,
)
from apm.erp import MockSapAdapter
from apm.optimizer.problem import build_problem
from tests.test_agents import FakeClient, agent, reply, text, tool


@pytest.fixture
def session(pipeline_engine):
    with session_scope(pipeline_engine) as s:
        yield s


def ctx_of(s, **kw):
    return ToolContext(session=s, now=latest_run(s).reference_date, planner_time_limit_s=1, **kw)


def candidate(s):
    """A machine that gets a job in the live planning problem."""
    ctx = ctx_of(s)
    job = build_problem(s, ctx.now).jobs[0]
    return ctx, job


def test_priority_adjustment_scales_the_job(session):
    ctx, job = candidate(session)
    base = job.priority_chf
    adjust_priority(ctx, job.machine_id, 1.5, "Customer runs a critical order this week")
    adjusted = next(j for j in build_problem(session, ctx.now).jobs
                    if j.machine_id == job.machine_id)  # fmt: skip
    assert adjusted.agent_factor == 1.5
    assert adjusted.priority_chf == pytest.approx(base * 1.5, rel=0.01)
    assert "critical order" in adjusted.reason

    # A new adjustment replaces the old one; 1.0 removes it.
    adjust_priority(ctx, job.machine_id, 0.8, "Weak signal")
    active = session.scalars(select(PriorityAdjustment).where(
        PriorityAdjustment.active.is_(True))).all()  # fmt: skip
    assert [a.factor for a in active] == [0.8]
    adjust_priority(ctx, job.machine_id, 1.0, "Back to formula")
    again = next(j for j in build_problem(session, ctx.now).jobs if j.machine_id == job.machine_id)
    assert again.agent_factor == 1.0 and again.priority_chf == pytest.approx(base, rel=0.01)

    with pytest.raises(ToolError):
        adjust_priority(ctx, job.machine_id, 3.0, "too much")
    with pytest.raises(ToolError):
        adjust_priority(ctx, job.machine_id, 1.2, " ")


def test_sensor_history_and_diagnosis(session):
    ctx, job = candidate(session)
    mid = job.machine_id
    hist = get_sensor_history(ctx, mid, 100)  # clamped to 45 days
    assert len(hist["days"]) == 45
    assert "corrected_deviation_sigma" in hist["signals"]["oil_temp_c"]
    assert get_service_history(ctx, mid)["machine_id"] == mid

    with pytest.raises(ToolError):
        save_diagnosis(ctx, mid, "NOT_A_MODE", True, "high", "x", [], "y", "z")
    out = save_diagnosis(ctx, mid, "COOLER_FOULING", False, "medium",
                         "Temperatures rise together.", ["oil temp +4σ", " "],
                         "Clean the cooler.", "We will clean the cooler.")  # fmt: skip
    d = session.get(AgentDiagnosis, out["diagnosis_id"])
    assert d.evidence == ["oil temp +4σ"] and d.assessment_id is not None

    row = next(r for group in get_fleet_overview(ctx).values() if isinstance(group, list)
               for r in group if isinstance(r, dict) and r.get("machine_id") == mid)  # fmt: skip
    assert row["agent_diagnosis"]["is_current"] is True


def test_coordinator_delegates_to_diagnosis_agent(session):
    _, job = candidate(session)
    mid = job.machine_id
    steps = [
        reply(tool("delegate_diagnosis", machine_ids=[mid], focus=None)),
        # diagnosis sub-agent
        reply(tool("save_diagnosis", machine_id=mid, failure_mode="UNCLEAR",
                   agrees_with_model=False, confidence="low", summary="Data is weak.",
                   evidence=["no clear trend"], recommended_action="Inspect.",
                   customer_summary="We will take a look.")),  # fmt: skip
        reply(text(f"{mid}: UNCLEAR, low")),
        # back in the coordinator
        reply(text("**Situation** Diagnosed.")),
    ]
    a, client = agent(session, steps)
    result = a.weekly_plan()
    assert result.tool_calls == ["delegate_diagnosis"]

    sub_req = client.calls[1]
    assert sub_req["model"] == SUBAGENT_MODEL and sub_req["output_config"] == {"effort": "low"}
    assert {t["name"] for t in sub_req["tools"]} == {
        "get_machine_details", "get_sensor_history", "get_service_history", "save_diagnosis"}
    delegated = client.tool_results(3)[0]["content"]
    assert '"UNCLEAR"' in delegated

    runs = session.scalars(select(AgentRun).order_by(AgentRun.id)).all()
    coord, sub = runs[-2], runs[-1]
    assert (coord.role, sub.role, sub.parent_id) == ("coordinator", "diagnosis", coord.id)
    assert session.scalars(select(AgentDiagnosis)).one().run_id == sub.id


def test_failed_sub_agent_becomes_tool_error(session):
    _, job = candidate(session)

    def boom(_):
        raise RuntimeError("overloaded")

    a, client = agent(session, [reply(tool("delegate_diagnosis", machine_ids=[job.machine_id],
                                           focus="x")), boom, reply(text("Done."))])  # fmt: skip
    assert a.weekly_plan().text == "Done."
    res = client.tool_results(2)[0]
    assert res["is_error"] and "diagnosis agent failed" in res["content"]
    assert session.scalars(select(AgentRun).where(AgentRun.role == "diagnosis")).one(
    ).stop_reason == "error"


def test_customer_tools_are_scoped(session):
    customers = session.scalars(select(Customer).order_by(Customer.id)).all()
    mine, other = customers[0], customers[1]
    ctx = ctx_of(session, customer_id=mine.id)
    own = my_machines(ctx)["machines"]
    assert own and all(session.get(Machine, m["machine_id"]).site.customer_id == mine.id
                       for m in own)  # fmt: skip
    foreign = next(m for site in other.sites for m in site.machines)
    with pytest.raises(ToolError):
        my_machine(ctx, foreign.id)
    with pytest.raises(ToolError):
        forward_request_to_dispatcher(ctx, foreign.id, "move it", None)
    out = forward_request_to_dispatcher(ctx, own[0]["machine_id"], "Please move to Friday", "Fri")
    r = session.get(DispatcherRequest, out["request_id"])
    assert (r.customer_id, r.status, r.source) == (mine.id, "open", "customer_chat")


def test_customer_chat_endpoint_and_hand_over(pipeline_engine, tmp_path):
    script = []

    def factory():
        return FakeClient(None, [script.pop(0) for _ in range(len(script))])

    app = create_app(pipeline_engine, web_dist=None, erp=MockSapAdapter(tmp_path / "sap.json"),
                     agent_triggers=False, agent_client_factory=factory)  # fmt: skip
    client = TestClient(app)
    with session_scope(pipeline_engine) as s:
        cid = s.scalars(select(Customer).order_by(Customer.id)).first().id
        mid = next(m.id for site in s.get(Customer, cid).sites for m in site.machines)

    script[:] = [reply(tool("forward_request_to_dispatcher", machine_id=mid,
                            request="Move visit to Friday", preferred_dates="Friday")),
                 reply(text("I forwarded it; the team will confirm."))]  # fmt: skip
    r = client.post(f"/api/customer/{cid}/chat",
                    json={"messages": [{"role": "user", "text": "Can you move my visit?"}]})
    assert r.status_code == 200 and "forwarded" in r.json()["reply"]
    assert client.post(f"/api/customer/{cid}/chat",
                       json={"messages": [{"role": "assistant", "text": "hi"}]}).status_code == 400

    req = client.get("/api/inbox").json()["requests"][0]
    assert req["machine_id"] == mid and req["status"] == "open"
    with session_scope(pipeline_engine) as s:
        run = s.get(AgentRun, r.json()["run_id"])
        assert (run.role, run.trigger, run.model) == ("customer_chat", "customer_portal",
                                                      SUBAGENT_MODEL)  # fmt: skip

    # Hand to agent: queued even with automatic triggers off, processed in the background.
    script[:] = [reply(text("Recorded the blocked day and re-planned."))]
    assert client.post(f"/api/requests/{req['request_id']}/agent").json()["status"] == (
        "handed_to_agent")
    app.state.triggers.wait(30)
    runs = client.get("/api/agent/runs").json()
    assert runs[0]["trigger"] == "customer_request" and not runs[0]["running"]
    assert "re-planned" in runs[0]["final_text"]
    assert client.post(f"/api/requests/{req['request_id']}/done").json()["status"] == "done"
    assert client.get("/api/inbox").json()["requests"] == []


def test_trigger_queue_is_off_by_default(pipeline_engine):
    t = AgentTriggers(pipeline_engine, enabled=False)
    assert t.fire("parts_delivery", "x") is False


def test_trigger_run_now_records_trigger(pipeline_engine):
    t = AgentTriggers(pipeline_engine, enabled=True,
                      client_factory=lambda: FakeClient(None, [reply(text("Nothing to do."))]))
    run_id = t.run_now(TriggerEvent("parts_delivery", "SAP delivered 2x SKU"))
    with session_scope(pipeline_engine) as s:
        run = s.get(AgentRun, run_id)
        assert (run.kind, run.trigger, run.stop_reason) == ("trigger", "parts_delivery", "end_turn")
        assert "parts delivery" in run.task
