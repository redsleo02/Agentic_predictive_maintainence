"""Agent roles: the coordinator and its specialist sub-agents.

Every role is the same tool-use loop (``MaintenanceAgent.run``) with its own system prompt
and tool set. The coordinator reaches the specialists through delegation tools; each
delegation is its own ``agent_run`` row linked to the coordinator's run (``parent_id``), so
the timeline shows who did what.
"""

from __future__ import annotations

from dataclasses import dataclass

from apm.agents.customer_chat import CUSTOMER_TOOLS
from apm.agents.prompts import (
    COMMS_SYSTEM_PROMPT,
    COMMS_TASK,
    CUSTOMER_CHAT_SYSTEM_PROMPT,
    DIAGNOSIS_SYSTEM_PROMPT,
    DIAGNOSIS_TASK,
    PARTS_SYSTEM_PROMPT,
    PARTS_TASK,
    SYSTEM_PROMPT,
)
from apm.agents.tools import (
    DIAGNOSIS_TOOLS,
    TOOLS_BY_NAME,
    Tool,
    ToolContext,
    ToolError,
    diagnosis_dict,
    latest_diagnosis,
)
from apm.agents.tools import TOOLS as BASE_TOOLS
from apm.db.models import JobStatus, MaintenanceJob

MAX_DIAGNOSES_PER_CALL = 8


def _delegate(ctx: ToolContext, role: str, task: str):
    """Run a specialist; its failure becomes a tool error the coordinator can handle."""
    if ctx.runner is None:
        raise ToolError("Delegation is only available inside an agent run")
    try:
        return ctx.runner.sub_agent().run_role(role, task)
    except ToolError:
        raise
    except Exception as e:  # API or network error inside the sub-agent
        raise ToolError(
            f"The {role} agent failed ({type(e).__name__}: {e}); "
            "do the step yourself with the direct tools or report it."
        ) from e


def delegate_diagnosis(ctx: ToolContext, machine_ids: list[int], focus: str | None) -> dict:
    ids = list(dict.fromkeys(int(i) for i in machine_ids))
    if not ids:
        raise ToolError("Give at least one machine id")
    if len(ids) > MAX_DIAGNOSES_PER_CALL:
        raise ToolError(f"At most {MAX_DIAGNOSES_PER_CALL} machines per call; split the list")
    task = DIAGNOSIS_TASK.format(
        now=ctx.now, machine_ids=", ".join(map(str, ids)),
        focus=f"\n\nFocus from the coordinator: {focus}" if focus else "",
    )  # fmt: skip
    result = _delegate(ctx, "diagnosis", task)
    diagnoses = {}
    for mid in ids:
        d = diagnosis_dict(latest_diagnosis(ctx.session, mid))
        diagnoses[str(mid)] = None if d is None else {
            k: d[k] for k in ("failure_mode", "agrees_with_model", "confidence", "summary",
                              "recommended_action")
        }  # fmt: skip
    return {"sub_run_id": result.run_id, "answer": result.text, "diagnoses": diagnoses}


def delegate_parts(ctx: ToolContext, instructions: str) -> dict:
    default = "Check parts for the planned jobs and run parts planning."
    task = PARTS_TASK.format(now=ctx.now, instructions=instructions.strip() or default)
    result = _delegate(ctx, "parts", task)
    return {"sub_run_id": result.run_id, "answer": result.text, "tool_calls": result.tool_calls}


def delegate_customer_communication(
    ctx: ToolContext, job_ids: list[int], instructions: str | None
) -> dict:
    s = ctx.session
    ids = list(dict.fromkeys(int(i) for i in job_ids))
    if not ids:
        raise ToolError("Give at least one job id")
    not_scheduled = [i for i in ids if (j := s.get(MaintenanceJob, i)) is None
                     or j.status != JobStatus.SCHEDULED]  # fmt: skip
    if not_scheduled:
        raise ToolError(f"Jobs {not_scheduled} do not exist or are not scheduled; "
                        "use list_jobs(status='scheduled')")  # fmt: skip
    task = COMMS_TASK.format(
        now=ctx.now, job_ids=", ".join(map(str, ids)),
        instructions=f"\n\nNote from the coordinator: {instructions}" if instructions else "",
    )  # fmt: skip
    result = _delegate(ctx, "customer_comms", task)
    return {"sub_run_id": result.run_id, "answer": result.text, "tool_calls": result.tool_calls}


DELEGATION_TOOLS: list[Tool] = [
    Tool("delegate_diagnosis",
         "Ask the diagnosis agent to read the sensor and service history of up to 8 machines "
         "and store a diagnosis for each (failure mode, confidence, evidence, recommended "
         "action, customer wording). Returns the stored diagnoses.",
         {"machine_ids": {"type": "array", "items": {"type": "integer"}},
          "focus": {"type": ["string", "null"],
                    "description": "Optional question or context for the diagnosis agent"}},
         delegate_diagnosis, writes=True),
    Tool("delegate_parts",
         "Ask the parts agent to check stock and lead times for the planned jobs and run parts "
         "planning. Call after the final re-plan.",
         {"instructions": {"type": "string",
                           "description": "What to check, incl. anything the forecast cannot "
                                          "know (e.g. a reported delivery delay)"}},
         delegate_parts, writes=True),
    Tool("delegate_customer_communication",
         "Ask the communication agent to draft customer notifications for scheduled jobs, "
         "using the diagnoses. Call after the final re-plan.",
         {"job_ids": {"type": "array", "items": {"type": "integer"}},
          "instructions": {"type": ["string", "null"],
                           "description": "Optional note, e.g. why a slot changed"}},
         delegate_customer_communication, writes=True),
]  # fmt: skip

COORDINATOR_TOOLS: list[Tool] = BASE_TOOLS + DELEGATION_TOOLS
READ_ONLY_TOOLS: list[Tool] = [t for t in BASE_TOOLS if not t.writes] + [
    t for t in DIAGNOSIS_TOOLS if not t.writes
]


def _pick(*names: str) -> list[Tool]:
    return [TOOLS_BY_NAME[n] for n in names]


@dataclass(frozen=True)
class Role:
    name: str
    system: str
    tools: list[Tool]
    sub_agent: bool  # runs on the sub-agent model at low effort


ROLES: dict[str, Role] = {
    "coordinator": Role("coordinator", SYSTEM_PROMPT, COORDINATOR_TOOLS, False),
    "diagnosis": Role("diagnosis", DIAGNOSIS_SYSTEM_PROMPT,
                      _pick("get_machine_details") + DIAGNOSIS_TOOLS, True),
    "parts": Role("parts", PARTS_SYSTEM_PROMPT,
                  _pick("list_jobs", "check_parts", "plan_parts_orders",
                        "propose_purchase_order"), True),
    "customer_comms": Role("customer_comms", COMMS_SYSTEM_PROMPT,
                           _pick("list_jobs", "get_machine_details",
                                 "draft_customer_notification"), True),
    "customer_chat": Role("customer_chat", CUSTOMER_CHAT_SYSTEM_PROMPT, CUSTOMER_TOOLS, True),
}  # fmt: skip
