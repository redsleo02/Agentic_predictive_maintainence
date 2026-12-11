"""Event-driven agent runs.

Events in the system (a customer declines a slot, parts arrive, a dispatcher hands a
customer request to the agent) call ``AgentTriggers.fire``. Runs are queued and executed
one after another in a background thread with their own database session, committing after
every step so the portal can follow them live. The coordinator decides what each event
requires.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.engine import Engine

from apm.db import session_scope

log = logging.getLogger(__name__)


@dataclass
class TriggerEvent:
    trigger: str
    text: str
    kind: str = "trigger"  # trigger | weekly_plan | event | diagnosis (text = machine ids)


class AgentTriggers:
    def __init__(
        self,
        engine: Engine,
        enabled: bool,
        client_factory: Callable[[], Any] | None = None,
        planner_time_limit_s: int = 5,
    ):
        self.engine = engine
        self.enabled = enabled
        self.client_factory = client_factory
        self.planner_time_limit_s = planner_time_limit_s
        self._queue: queue.Queue[TriggerEvent | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.processed = 0
        self.last_error: str | None = None
        self._starting = False  # event picked up, its run not stored yet

    @property
    def pending(self) -> int:
        """Events that have no stored run yet."""
        return self._queue.qsize() + self._starting

    def fire(self, trigger: str, text: str, kind: str = "trigger", force: bool = False) -> bool:
        """Queue an agent run. Returns False when automatic runs are switched off (``force``
        queues anyway: runs the dispatcher started by hand)."""
        if not (self.enabled or force):
            return False
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._work, name="agent-triggers",
                                                daemon=True)  # fmt: skip
                self._thread.start()
        self._queue.put(TriggerEvent(trigger, text, kind))
        return True

    def wait(self, timeout: float = 60) -> None:
        """Block until all queued events are processed (tests, CLI)."""
        done = threading.Event()

        def _join():
            self._queue.join()
            done.set()

        threading.Thread(target=_join, daemon=True).start()
        done.wait(timeout)

    def _run_stored(self) -> None:
        self._starting = False

    def run_now(self, event: TriggerEvent) -> int | None:
        """Process one event synchronously; returns the run id."""
        from apm.agents import MaintenanceAgent, ToolContext
        from apm.analysis.data import latest_run

        with session_scope(self.engine) as s:
            ctx = ToolContext(session=s, now=latest_run(s).reference_date,
                              planner_time_limit_s=self.planner_time_limit_s)  # fmt: skip
            client = self.client_factory() if self.client_factory else None
            agent = MaintenanceAgent(ctx, client=client, checkpoint=True, trigger=event.trigger)
            agent.on_start = self._run_stored
            if event.kind == "weekly_plan":
                return agent.weekly_plan().run_id
            if event.kind == "event":
                return agent.handle_event(event.text).run_id
            if event.kind == "diagnosis":
                from apm.agents.prompts import DIAGNOSIS_TASK

                sub = agent.sub_agent()
                sub.on_start = self._run_stored
                task = DIAGNOSIS_TASK.format(now=ctx.now, machine_ids=event.text, focus="")
                return sub.run_role("diagnosis", task).run_id
            return agent.on_trigger(event.trigger, event.text).run_id

    def _work(self) -> None:
        while True:
            event = self._queue.get()
            try:
                if event is None:
                    return
                self._starting = True
                self.run_now(event)
                self.processed += 1
                self.last_error = None
            except Exception as e:  # recorded on the run; keep the worker alive
                self.last_error = (
                    f"{event.trigger}: {type(e).__name__}: {(str(e).splitlines() or [''])[0]}"
                )
                log.exception("Agent trigger %s failed", event.trigger if event else "?")
            finally:
                self._starting = False
                self._queue.task_done()
