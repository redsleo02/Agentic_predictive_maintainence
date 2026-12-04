"""Agent loop on the Claude Messages API, with every tool call logged to the database.

A small manual loop instead of a framework: tools run locally against the database and the
optimizer, every call is recorded in ``agent_action``, and tests can replace the client with
a scripted fake.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from apm.agents.prompts import ASK_TASK, EVENT_TASK, SYSTEM_PROMPT, WEEKLY_PLAN_TASK
from apm.agents.tools import READ_ONLY_TOOLS, TOOLS, Tool, ToolContext, ToolError
from apm.db.models import AgentAction, AgentRun

DEFAULT_MODEL = "claude-opus-5-5"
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


def demo_mode() -> bool:
    """Scripted demo agent instead of the Claude API: forced with APM_AGENT_MODE=demo, or
    automatic when no ANTHROPIC_API_KEY is set (APM_AGENT_MODE=live disables the fallback)."""
    mode = os.environ.get("APM_AGENT_MODE", "auto").lower()
    if mode in ("demo", "live"):
        return mode == "demo"
    return not os.environ.get("ANTHROPIC_API_KEY")


def default_client():
    import anthropic

    # Credentials come from ANTHROPIC_API_KEY (or another configured Anthropic credential).
    return anthropic.Anthropic()


class MaintenanceAgent:
    def __init__(
        self,
        ctx: ToolContext,
        client: Any = None,
        model: str | None = None,
        effort: str = "medium",
        max_turns: int = 30,
    ):
        self.ctx = ctx
        if client is None and demo_mode():
            from apm.agents.demo import DEMO_MODEL, DemoClient

            client, model = DemoClient(ctx.session, ctx.now), DEMO_MODEL
        self.client = client or default_client()
        self.model = model or os.environ.get("APM_CLAUDE_MODEL", DEFAULT_MODEL)
        self.effort = effort
        self.max_turns = max_turns

    # ------------------------------------------------------------------ entry points

    def weekly_plan(self) -> AgentResult:
        return self.run("weekly_plan", WEEKLY_PLAN_TASK.format(now=self.ctx.now), TOOLS)

    def handle_event(self, text: str) -> AgentResult:
        return self.run("event", EVENT_TASK.format(now=self.ctx.now, text=text), TOOLS)

    def ask(self, question: str) -> AgentResult:
        return self.run("ask", ASK_TASK.format(now=self.ctx.now, text=question), READ_ONLY_TOOLS)

    # ------------------------------------------------------------------ loop

    def run(self, kind: str, task: str, tools: list[Tool]) -> AgentResult:
        session = self.ctx.session
        run = AgentRun(kind=kind, task=task, model=self.model, started_at=_now())
        session.add(run)
        session.flush()
        by_name = {t.name: t for t in tools}
        messages: list[dict] = [{"role": "user", "content": task}]
        calls: list[str] = []
        text, stop = "", "max_turns"

        for turn in range(1, self.max_turns + 1):
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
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
        session.flush()
        return AgentResult(run.id, run.final_text, stop, run.turns, calls)

    def _execute(self, run: AgentRun, seq: int, tools: dict[str, Tool], block) -> tuple[str, bool]:
        tool = tools.get(block.name)
        inp = dict(block.input or {})
        if tool is None:
            output, is_error = f"Unknown or not permitted tool: {block.name}", True
        else:
            try:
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
        self.ctx.session.flush()
        return output, is_error
