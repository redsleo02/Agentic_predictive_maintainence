"""Agent loop on the Claude Messages API, with every tool call logged to the database.

A small manual loop instead of a framework: tools run locally against the database and the
optimizer, every call is recorded in ``agent_action``, and tests can replace the client with
a scripted fake.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from apm.agents.prompts import (
    ASK_TASK,
    EVENT_TASK,
    SYSTEM_PROMPT,
    TRIGGER_TASK,
    WEEKLY_PLAN_TASK,
)
from apm.agents.roles import COORDINATOR_TOOLS, READ_ONLY_TOOLS, ROLES
from apm.agents.tools import Tool, ToolContext, ToolError
from apm.db.models import AgentAction, AgentRun

DEFAULT_MODEL = "claude-opus-5-5"
# Specialist sub-agents (diagnosis, parts, communication, customer chat) run on a cheaper
# model at low effort; the coordinator keeps the default model.
SUBAGENT_MODEL = "claude-sonnet-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOOL_OUTPUT_CHARS = 20_000


@dataclass
class AgentResult:
    run_id: int
    text: str
    stop_reason: str
    turns: int
    tool_calls: list[str] = field(default_factory=list)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def default_client():
    import anthropic

    # Zero-arg client: uses ANTHROPIC_API_KEY if set, otherwise the profile stored by
    # `ant auth login` (~/.config/anthropic/). No key needs to be configured here.
    return anthropic.Anthropic()


class MaintenanceAgent:
    def __init__(
        self,
        ctx: ToolContext,
        client: Any = None,
        model: str | None = None,
        effort: str = "medium",
        max_turns: int = 30,
        trigger: str = "manual",
        parent_id: int | None = None,
        checkpoint: bool = False,
    ):
        self.ctx = ctx
        self.client = client or default_client()
        self.model = model or os.environ.get("APM_CLAUDE_MODEL", DEFAULT_MODEL)
        self.effort = effort
        self.max_turns = max_turns
        self.trigger = trigger
        self.parent_id = parent_id
        # Commit after every step (background runs): progress is visible to the portal
        # while the run is going, and SQLite is not locked for the whole run.
        self.checkpoint = checkpoint
        self.on_start = None  # called once the run is stored

    # ------------------------------------------------------------------ entry points

    def weekly_plan(self) -> AgentResult:
        return self.run("weekly_plan", WEEKLY_PLAN_TASK.format(now=self.ctx.now),
                        COORDINATOR_TOOLS)  # fmt: skip

    def handle_event(self, text: str) -> AgentResult:
        return self.run("event", EVENT_TASK.format(now=self.ctx.now, text=text), COORDINATOR_TOOLS)

    def on_trigger(self, trigger: str, text: str) -> AgentResult:
        """Run started automatically by an event in the system (see ``agents.triggers``)."""
        self.trigger = trigger
        task = TRIGGER_TASK.format(now=self.ctx.now, trigger=trigger.replace("_", " "), text=text)
        return self.run("trigger", task, COORDINATOR_TOOLS)

    def ask(self, question: str) -> AgentResult:
        return self.run("ask", ASK_TASK.format(now=self.ctx.now, text=question), READ_ONLY_TOOLS)

    def run_role(self, role: str, task: str, messages: list[dict] | None = None) -> AgentResult:
        r = ROLES[role]
        return self.run(role, task, r.tools, system=r.system, role=role, messages=messages)

    def customer_chat(self, customer_id: int, history: list[dict]) -> AgentResult:
        """``history``: [{"role": "user"|"assistant", "text": ...}], ending with the user."""
        if not history or history[-1]["role"] != "user":
            raise ValueError("The conversation must end with a customer message")
        self.ctx = replace(self.ctx, customer_id=customer_id)
        messages = [{"role": m["role"], "content": m["text"]} for m in history[-20:]]
        if messages[0]["role"] != "user":
            messages = messages[1:]
        today = f"Today is {self.ctx.now:%A %Y-%m-%d}.\n\n"
        messages[0] = {"role": "user", "content": today + messages[0]["content"]}
        return self.run_role("customer_chat", history[-1]["text"], messages=messages)

    def sub_agent(self) -> MaintenanceAgent:
        """A specialist agent sharing client and session, linked to the current run."""
        sub_model = os.environ.get("APM_CLAUDE_SUBAGENT_MODEL", SUBAGENT_MODEL)
        return MaintenanceAgent(replace(self.ctx, runner=None, run_id=None), client=self.client,
                                model=sub_model, effort="low", max_turns=20,
                                trigger=self.trigger, parent_id=self.ctx.run_id,
                                checkpoint=self.checkpoint)  # fmt: skip

    # ------------------------------------------------------------------ loop

    def _save(self) -> None:
        if self.checkpoint:
            self.ctx.session.commit()
        else:
            self.ctx.session.flush()

    def run(
        self,
        kind: str,
        task: str,
        tools: list[Tool],
        system: str = SYSTEM_PROMPT,
        role: str = "coordinator",
        messages: list[dict] | None = None,
    ) -> AgentResult:
        session = self.ctx.session
        run = AgentRun(kind=kind, task=task, model=self.model, started_at=_now(), role=role,
                       trigger=self.trigger, parent_id=self.parent_id)  # fmt: skip
        session.add(run)
        session.flush()
        self.ctx.runner, self.ctx.run_id = self, run.id
        self._save()
        if self.on_start:
            self.on_start()
        try:
            return self._loop(run, tools, system, messages or [{"role": "user", "content": task}])
        except Exception as e:
            session.rollback() if self.checkpoint else None
            run = session.get(AgentRun, run.id) or run
            run.stop_reason = "error"
            run.final_text = f"The agent stopped with an error: {type(e).__name__}: {e}"
            run.finished_at = _now()
            self._save()
            raise

    def _loop(self, run: AgentRun, tools: list[Tool], system: str, messages: list[dict]):
        by_name = {t.name: t for t in tools}
        calls: list[str] = []
        text, stop = "", "max_turns"

        for turn in range(1, self.max_turns + 1):
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=system,
                tools=[t.schema() for t in tools],
                messages=messages,
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
            run.turns = turn
            usage = getattr(response, "usage", None)
            if usage is not None:
                run.input_tokens += (
                    (usage.input_tokens or 0)
                    + (getattr(usage, "cache_read_input_tokens", 0) or 0)
                    + (getattr(usage, "cache_creation_input_tokens", 0) or 0)
                )
                run.output_tokens += usage.output_tokens or 0
            # Append the full content unchanged (thinking blocks included).
            messages.append({"role": "assistant", "content": response.content})
            stop = response.stop_reason

            if stop == "tool_use":
                results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    calls.append(block.name)
                    output, is_error = self._execute(run, len(calls), by_name, block)
                    results.append({"type": "tool_result", "tool_use_id": block.id,
                                    "content": output, "is_error": is_error})  # fmt: skip
                messages.append({"role": "user", "content": results})
                self._save()
                continue
            if stop == "pause_turn":
                continue
            text = "\n".join(b.text for b in response.content if b.type == "text").strip()
            if stop == "refusal":
                text = text or "The model declined this request."
            elif stop == "max_tokens":
                text += "\n\n[Answer cut off: output token limit reached.]"
            break
        else:
            stop = "max_turns"

        run.stop_reason = stop
        run.final_text = text or "[No answer: turn limit reached.]"
        run.finished_at = _now()
        self._save()
        return AgentResult(run.id, run.final_text, stop, run.turns, calls)

    def _execute(self, run: AgentRun, seq: int, tools: dict[str, Tool], block) -> tuple[str, bool]:
        tool = tools.get(block.name)
        inp = dict(block.input or {})
        if tool is None:
            output, is_error = f"Unknown or not permitted tool: {block.name}", True
        else:
            try:
                # Nested runs (delegation) reuse the context; restore this run's identity.
                self.ctx.runner, self.ctx.run_id = self, run.id
                result = tool.fn(self.ctx, **inp)
                output, is_error = json.dumps(result, default=str, ensure_ascii=False), False
            except ToolError as e:
                output, is_error = str(e), True
            except TypeError as e:  # wrong or missing arguments
                output, is_error = f"Invalid arguments for {block.name}: {e}", True
        if len(output) > MAX_TOOL_OUTPUT_CHARS:
            output = output[:MAX_TOOL_OUTPUT_CHARS] + "... [truncated]"
        self.ctx.session.add(AgentAction(run_id=run.id, seq=seq, tool=block.name, input=inp,
                                         output=output, is_error=is_error,
                                         created_at=_now()))  # fmt: skip
        self._save()  # background runs: release the database before the next (slow) tool
        return output, is_error
