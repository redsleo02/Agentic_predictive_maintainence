"""Demo mode for the maintenance agent: a scripted stand-in for the Claude API.

Used when no ANTHROPIC_API_KEY is set (or with ``APM_AGENT_MODE=demo``), so the agent can be
shown in a presentation without an API key. It plugs into the real agent loop in place of the
Anthropic client: the loop, the tools, the database writes and the tool-call log are the real
ones. Only the decisions the model would make (which tool to call next, what to write) are
hardcoded here, and the briefings are filled in from the actual tool results.

Supported requests:
- weekly plan: fleet overview, technicians, re-plan, parts, notification drafts, briefing
- events: a technician calling in sick / on vacation ("Lea Hoffmann called in sick for
  Tuesday"), a customer rejecting days ("Brauerei Talblick rejects Wednesday, they have a big
  order until Friday"), a part delay ("OIL-SEP-AC-S45 is delayed"); other events get an
  overview and an honest "cannot handle this in demo mode"
- questions: about one machine ("Why is machine 12 at the top of the list?"), spare parts,
  technicians, Code Red, or the fleet in general
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from apm.db.models import Customer, Technician

DEMO_MODEL = "demo (scripted, no API key)"

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_ids = itertools.count(1)


# --------------------------------------------------------------------------- response helpers


def _text(t: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=t)


def _tool(name: str, **inp: Any) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=f"toolu_demo_{next(_ids)}", name=name, input=inp)


def _reply(*blocks: SimpleNamespace) -> SimpleNamespace:
    stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    usage = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                            cache_creation_input_tokens=0)  # fmt: skip
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage)


def _chf(x: float) -> str:
    return f"CHF {x:,.0f}".replace(",", "'")


def _slot(s: str | None) -> str:
    """'Mon 2026-11-30 14:00' -> 'Mon 30.11. 14:00'."""
    if not s:
        return "not scheduled"
    try:
        dt = datetime.strptime(s, "%a %Y-%m-%d %H:%M")
    except ValueError:
        return s
    return dt.strftime("%a %d.%m. %H:%M")


# --------------------------------------------------------------------------- client


class DemoClient:
    """Mimics ``anthropic.Anthropic().beta.messages.create`` with scripted decisions."""

    def __init__(self, session: Session, now: datetime):
        self.session, self.now = session, now
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    # The agent loop calls this once per turn with the whole conversation so far.
    def create(self, *, messages: list[dict], **_: Any) -> SimpleNamespace:
        task = messages[0]["content"]
        results = self._results(messages)
        if "Prepare this week's maintenance plan" in task:
            return self._weekly(results)
        if "The dispatcher reports:" in task:
            return self._event(_quoted(task), results)
        return self._ask(_quoted(task), results)

    @staticmethod
    def _results(messages: list[dict]) -> list[tuple[str, Any]]:
        """(tool name, parsed result) of every tool call so far, in order."""
        names = {}
        out = []
        for msg in messages[1:]:
            content = msg["content"]
            if msg["role"] == "assistant":
                for b in content:
                    if getattr(b, "type", None) == "tool_use":
                        names[b.id] = b.name
            else:
                for r in content:
                    if isinstance(r, dict) and r.get("type") == "tool_result":
                        try:
                            data = json.loads(r["content"])
                        except (ValueError, TypeError):
                            data = {"error": r["content"]}
                        if r.get("is_error"):
                            data = {"error": r["content"]}
                        out.append((names.get(r["tool_use_id"], "?"), data))
        return out

    # ------------------------------------------------------------------ weekly plan

    def _weekly(self, results: list[tuple[str, Any]]) -> SimpleNamespace:
        done = [n for n, _ in results]
        if not done:
            return _reply(_text("I'll start with the state of the fleet and the team."),
                          _tool("get_fleet_overview"), _tool("get_technicians"))  # fmt: skip
        if "run_planner" not in done:
            return _reply(_text("Re-planning the week with the optimizer from the latest "
                                "assessments, absences and stock."), _tool("run_planner"))  # fmt: skip
        if "plan_parts_orders" not in done:
            return _reply(_text("Checking spare parts for the planned jobs and the forecast."),
                          _tool("check_parts", sku=None), _tool("plan_parts_orders"))  # fmt: skip
        if "draft_customer_notification" not in done:
            drafts = self._draft_calls(_last(results, "run_planner"))
            if drafts:
                return _reply(_text("Drafting the customer notifications for the scheduled "
                                    "visits."), *drafts)  # fmt: skip
        return _reply(_text(self._briefing(results)))

    def _draft_calls(self, plan: dict | None) -> list[SimpleNamespace]:
        if not plan:
            return []
        return [_tool("draft_customer_notification", job_id=j["job_id"], message=_message(j))
                for j in plan.get("scheduled", [])]  # fmt: skip

    def _briefing(self, results: list[tuple[str, Any]], intro: str | None = None) -> str:
        overview = _last(results, "get_fleet_overview") or {}
        plan = _last(results, "run_planner") or {}
        parts = _last(results, "check_parts") or {}
        orders = (_last(results, "plan_parts_orders") or {}).get("created", [])
        orders += [r for n, r in results if n == "propose_purchase_order" and "error" not in r]
        drafts = [r for n, r in results if n == "draft_customer_notification" and "error" not in r]
        techs = (_last(results, "get_technicians") or {}).get("technicians", [])

        scheduled = plan.get("scheduled", [])
        unscheduled = plan.get("not_scheduled", [])
        kpis = plan.get("kpis", {})
        down = overview.get("machines_down", [])
        at_risk = overview.get("machines_at_risk", [])
        code_red = [j for j in scheduled + unscheduled if j.get("code_red")]

        lines = []
        if intro:
            lines += [intro, ""]
        lines.append("**Situation**")
        sit = []
        if overview:
            sit.append(f"{len(down)} machine(s) down and {len(at_risk)} at risk out of "
                       f"{overview.get('machines', 50)}.")  # fmt: skip
        for j in code_red:
            what = ("stopped with a fault" if j["failure_mode"].startswith("unknown")
                    else j["failure_mode"])
            sit.append(f"Code Red: machine {j['machine_id']} at {j['customer']} ({what}).")
        if kpis:
            sit.append(f"{kpis['jobs_scheduled']} jobs planned this week.")
        lines.append(" ".join(sit) or "No changes to the fleet.")

        lines += ["", "**Decisions**"]
        if kpis:
            opt, naive = kpis["total_expected_cost_chf"], kpis["naive_dispatch_total_cost_chf"]
            saving = naive - opt
            idle = kpis.get("share_in_idle_windows")
            lines.append(
                f"- Re-planned with the optimizer: expected cost {_chf(opt)} vs {_chf(naive)} "
                f"with naive dispatching ({_chf(saving)} less, "
                f"{saving / naive:.0%}), {kpis['travel_km']:,} km travel, "
                f"{kpis['production_stop_h']} h of production stop"
                + (f", {idle:.0%} of predictive jobs in idle windows." if idle else ".")
            )
        for j in code_red:
            if j.get("scheduled_start"):
                lines.append(f"- Code Red first: machine {j['machine_id']} gets "
                             f"{j['technician']} on {_slot(j['scheduled_start'])}.")  # fmt: skip
        for j in scheduled[:4]:
            if j in code_red:
                continue
            lines.append(f"- Machine {j['machine_id']} ({j['customer']}, {j['failure_mode']}): "
                         f"{_slot(j['scheduled_start'])}, {j['technician']}.")  # fmt: skip
        if orders:
            skus = ", ".join(f"{o['quantity']}× {o['sku']}" for o in orders[:4])
            lines.append(f"- Spare parts: {len(orders)} order(s) created ({skus}"
                         + (", …" if len(orders) > 4 else "") + ").")  # fmt: skip
        if drafts:
            lines.append(f"- Drafted {len(drafts)} customer notification(s) for the scheduled "
                         "visits.")  # fmt: skip

        lines += ["", "**Needs your approval**"]
        need = []
        if drafts:
            need.append(f"- {len(drafts)} notification draft(s) in *Agent & approvals*: "
                        "nothing is sent until you approve.")  # fmt: skip
        proposed = [o for o in orders if o.get("status", "proposed").startswith("proposed")]
        if proposed:
            need.append(f"- {len(proposed)} purchase order(s) above the auto-approval limit.")
        blackout = [j for j in scheduled if j.get("needs_customer_approval")]
        for j in blackout:
            need.append(f"- Machine {j['machine_id']} is planned inside a customer blackout "
                        "(Code Red): needs the customer's OK.")  # fmt: skip
        for j in unscheduled:
            need.append(f"- Not scheduled: machine {j['machine_id']} ({j['failure_mode']}), "
                        "please decide.")  # fmt: skip
        lines += need or ["- Nothing."]

        lines += ["", "**Watch**"]
        watch = []
        planned = {j["machine_id"] for j in scheduled}
        for m in at_risk:
            if m["machine_id"] not in planned and len(watch) < 2:
                watch.append(f"- Machine {m['machine_id']} ({m['customer']}): "
                             f"{m['likely_failure'] or 'deviation'}, P(30 d) "
                             f"{m['p_fail_30d']:.0%}; not yet due this week.")  # fmt: skip
        for jw in parts.get("jobs_waiting_for_parts", [])[:2]:
            watch.append(f"- Job {jw['job_id']} (machine {jw['machine_id']}) waits for "
                         f"{jw['sku']}.")  # fmt: skip
        for t in techs:
            for a in t.get("absences", [])[:1]:
                watch.append(f"- {t['name']}: {a['reason'].lower()} {a['start']} to {a['end']}.")
        lines += watch[:5] or ["- Nothing unusual."]
        return "\n".join(lines)

    # ------------------------------------------------------------------ events

    def _event(self, text: str, results: list[tuple[str, Any]]) -> SimpleNamespace:
        done = [n for n, _ in results]
        record = self._parse_event(text)
        if record is None:
            if not done:
                return _reply(_text("Let me look at the current situation first."),
                              _tool("get_fleet_overview"))  # fmt: skip
            return _reply(_text(
                "**Demo mode:** I can record technician absences (sick, vacation, training), "
                "customers rejecting days and part delays, then re-plan. I could not map this "
                f"event to one of those: “{text}”. Nothing was changed.\n\n"
                + self._situation_line(_last(results, "get_fleet_overview"))))  # fmt: skip

        tool_name, args, why = record
        if tool_name == "propose_purchase_order":
            return self._part_delay(args, results)
        if tool_name not in done:
            return _reply(_text(why + " First a snapshot of the current schedule."),
                          _tool("list_jobs", status="scheduled"),
                          _tool(tool_name, **args))  # fmt: skip
        if "error" in (_last(results, tool_name) or {}):
            return _reply(_text(f"I could not record this: {_last(results, tool_name)['error']}"))
        if "run_planner" not in done:
            return _reply(_text("Recorded. Re-planning the affected jobs."), _tool("run_planner"))
        if "draft_customer_notification" not in done:
            drafts = self._draft_calls(_last(results, "run_planner"))
            if drafts:
                return _reply(_text("The re-plan replaced the earlier drafts; drafting the "
                                    "notifications again."), *drafts)  # fmt: skip
        recorded = (_last(results, tool_name) or {}).get("recorded", "")
        before = (_last(results, "list_jobs") or {}).get("jobs", [])
        after = (_last(results, "run_planner") or {}).get("scheduled", [])
        intro = f"Recorded: {recorded}.\n\n**What changed**\n" + _changes(before, after, args)
        return _reply(_text(self._briefing(results, intro=intro)))

    def _parse_event(self, text: str) -> tuple[str, dict, str] | None:
        low = text.lower()
        days = self._dates(low)

        # Technician absence
        tech = self._match(low, [t.name for t in self.session.scalars(select(Technician))])
        if tech and re.search(r"\b(sick|ill|vacation|holiday|absent|training|day off|"
                              r"not available|unavailable)\b", low):
            reason = ("Sick" if re.search(r"\b(sick|ill)\b", low) else
                      "Vacation" if ("vacation" in low or "holiday" in low) else
                      "Training" if "training" in low else "Unavailable")  # fmt: skip
            start, end = days or (self.now.date(), self.now.date())
            return ("add_technician_absence",
                    {"technician_name": tech, "start_date": str(start), "end_date": str(end),
                     "reason": reason},
                    f"{tech} is unavailable ({reason.lower()}). Recording the absence.")  # fmt: skip

        # Customer rejects days / no maintenance
        customers = [c.name for c in self.session.scalars(select(Customer))]
        cust = self._match(low, customers)
        if cust and any(w in low for w in ("reject", "no maintenance", "not possible", "decline",
                                           "block", "busy", "order", "cannot", "can't")):
            start, end = days or (self.now.date(), self.now.date() + timedelta(days=4))
            m = re.search(r"machine\s*#?(\d+)", low)
            reason = text.split(",", 1)[1].strip() if "," in text else "Customer request"
            return ("add_customer_blackout",
                    {"customer_name": cust, "start_date": str(start), "end_date": str(end),
                     "reason": reason[:200], "machine_id": int(m.group(1)) if m else None},
                    f"{cust} does not want maintenance from {start:%a %d.%m.} to "
                    f"{end:%a %d.%m.}. Recording the blackout.")  # fmt: skip

        # Part delay
        sku = re.search(r"\b([A-Z][A-Z0-9]+(?:-[A-Z0-9]+){1,})\b", text)
        if sku and any(w in low for w in ("delay", "late", "backorder", "out of stock")):
            return ("propose_purchase_order", {"sku": sku.group(1)}, "")
        return None

    def _part_delay(self, args: dict, results: list[tuple[str, Any]]) -> SimpleNamespace:
        done = [n for n, _ in results]
        sku = args["sku"]
        if "check_parts" not in done:
            return _reply(_text(f"Checking stock, reservations and open orders for {sku}."),
                          _tool("check_parts", sku=sku))  # fmt: skip
        info = _last(results, "check_parts")
        if "error" in info or not info.get("parts"):
            return _reply(_text(f"I could not find part {sku}: {info.get('error', '')}"))
        p = info["parts"][0]
        if "propose_purchase_order" not in done:
            qty = max(p["reorder_point"] - p["free"] - p["on_order"], 0) + p["reserved_for_jobs"]
            qty = max(qty, p["safety_stock"], 1)
            return _reply(_text("The delayed delivery leaves the reserved jobs exposed; proposing "
                                "a backup order."),
                          _tool("propose_purchase_order", sku=p["sku"], quantity=qty,
                                reason=f"Backup order: the open delivery of {p['sku']} is "
                                       "delayed (reported by the dispatcher)."))  # fmt: skip
        po = _last(results, "propose_purchase_order")
        return _reply(_text(
            f"**{p['sku']}** ({p['name']}): stock {p['stock']}, {p['reserved_for_jobs']} reserved "
            f"for open jobs, {p['on_order']} on order, lead time {p['lead_time_days']} days.\n\n"
            f"I proposed purchase order #{po.get('purchase_order_id')} for {po.get('quantity')} "
            f"pieces ({_chf(po.get('value_chf', 0))}, supplier {po.get('supplier')}), delivery "
            f"{po.get('expected_delivery_if_approved_today')} if approved today. "
            "**Needs your approval** in *Agent & approvals*. Jobs keep their slots; if the "
            "parts do not arrive in time, re-plan and they move to the delivery date."))

    def _match(self, low: str, names: list[str]) -> str | None:
        """Name whose full name, or first word, or last word appears in the text."""
        for n in names:
            if n.lower() in low:
                return n
        for n in names:
            words = [w for w in re.split(r"[\s&]+", n.lower()) if len(w) > 3]
            words = [w for w in words if w not in ("gmbh", "kg", "ag", "eg", "produktion")]
            if words and (words[0] in low or (len(words) > 1 and words[-1] in low)):
                return n
        return None

    def _dates(self, low: str) -> tuple[date, date] | None:
        """Dates mentioned in the text: weekdays, today/tomorrow, ISO dates; 'until' = range."""
        today = self.now.date()

        def weekday(name: str) -> date:
            d = (_WEEKDAYS.index(name) - today.weekday()) % 7
            return today + timedelta(days=d)

        found = []
        for m in re.finditer(r"\b(\d{4}-\d{2}-\d{2}|today|tomorrow|" + "|".join(_WEEKDAYS)
                             + r")\b", low):  # fmt: skip
            w = m.group(1)
            if w == "today":
                found.append(today)
            elif w == "tomorrow":
                found.append(today + timedelta(days=1))
            elif w in _WEEKDAYS:
                found.append(weekday(w))
            else:
                found.append(date.fromisoformat(w))
        if not found:
            if "this week" in low:
                return today, today + timedelta(days=5)
            return None
        if len(found) > 1 and re.search(r"\b(until|to|through|till)\b", low):
            return min(found), max(found)
        return found[0], found[0]

    # ------------------------------------------------------------------ questions

    def _ask(self, q: str, results: list[tuple[str, Any]]) -> SimpleNamespace:
        low = q.lower()
        done = [n for n, _ in results]
        m = re.search(r"(?:machine|m|#)\s*#?(\d+)", low)
        if m:
            mid = int(m.group(1))
            if not done:
                return _reply(_tool("get_machine_details", machine_id=mid),
                              _tool("list_jobs", status=None))  # fmt: skip
            return _reply(_text(self._answer_machine(mid, results)))
        if any(w in low for w in ("part", "stock", "order", "inventory")):
            if not done:
                return _reply(_tool("check_parts", sku=None))
            return _reply(_text(self._answer_parts(_last(results, "check_parts"))))
        if any(w in low for w in ("technician", "who ", "team", "absence", "sick")):
            if not done:
                return _reply(_tool("get_technicians"))
            return _reply(_text(self._answer_techs(_last(results, "get_technicians"))))
        if not done:
            return _reply(_tool("get_fleet_overview"), _tool("list_jobs", status=None))
        return _reply(_text(self._answer_fleet(_last(results, "get_fleet_overview"),
                                               _last(results, "list_jobs"))))  # fmt: skip

    def _answer_machine(self, mid: int, results: list[tuple[str, Any]]) -> str:
        d = _last(results, "get_machine_details") or {}
        if "error" in d:
            return f"I could not find machine {mid}: {d['error']}"
        jobs = (_last(results, "list_jobs") or {}).get("jobs", [])
        ranked = [j for j in jobs if j["status"] in ("proposed", "scheduled", "confirmed")]
        rank = next((i + 1 for i, j in enumerate(ranked) if j["machine_id"] == mid), None)
        job = next((j for j in ranked if j["machine_id"] == mid), None)
        c, a = d["customer"], d.get("assessment") or {}
        out = [f"**Machine {mid}** ({d['model']}, {c['name']}, {d['site']['city']}) is "
               f"**{d['status']}**, criticality {d['criticality']} of 3, "
               f"{d['usage_pattern'].replace('_', ' ')}."]  # fmt: skip
        if d["status"] == "down":
            out.append("It stopped with a fault and needs a corrective repair.")
        elif a:
            out.append(f"Health {a['health']:.0f}/100, P(failure) {a['p_fail_7d']:.0%} within 7 "
                       f"days and {a['p_fail_30d']:.0%} within 30 days. {a['explanation']}")
        out.append(f"A breakdown costs {c['name']} about {_chf(c['downtime_cost_chf_per_h'])} per "
                   f"hour of lost production (before the criticality factor), for the "
                   f"{c['sla_response_hours']} h Connected Care response time plus the repair.")
        if job:
            where = f"#{rank} of {len(ranked)} open jobs" if rank else "on the list"
            out.append(f"\nIt is {where} with a priority of {_chf(job['priority_chf'])}"
                       f"{' (Code Red)' if job['code_red'] else ''}: {job['reason']}")
            if job.get("scheduled_start"):
                out.append(f"Planned: {_slot(job['scheduled_start'])}, {job['technician']}, "
                           f"{job['duration_h']} h.")
            else:
                out.append("Not scheduled yet.")
        else:
            out.append("\nThere is no open job for this machine.")
        return " ".join(out)

    @staticmethod
    def _answer_parts(p: dict | None) -> str:
        if not p:
            return "No parts information."
        rows = p.get("parts", [])
        out = [f"{len(rows)} part(s) are below their reorder point."]
        for r in rows[:6]:
            out.append(f"- {r['sku']}: {r['free']} free, {r['on_order']} on order, reorder point "
                       f"{r['reorder_point']}, lead time {r['lead_time_days']} d")
        wait = p.get("jobs_waiting_for_parts", [])
        out.append(f"{len(wait)} job(s) wait for parts." if wait else "No job waits for parts.")
        return "\n".join(out)

    @staticmethod
    def _answer_techs(t: dict | None) -> str:
        out = []
        for x in (t or {}).get("technicians", []):
            ab = "; ".join(f"{a['reason']} {a['start']}–{a['end']}" for a in x["absences"])
            out.append(f"- **{x['name']}** ({x['home_base']}): {', '.join(x['skills'])}; "
                       f"{len(x['assigned_jobs'])} job(s) assigned" + (f"; {ab}" if ab else ""))
        return "\n".join(out) or "No technicians found."

    def _answer_fleet(self, o: dict | None, jobs: dict | None) -> str:
        out = [self._situation_line(o)]
        ranked = [j for j in (jobs or {}).get("jobs", [])
                  if j["status"] in ("proposed", "scheduled", "confirmed")][:5]  # fmt: skip
        if ranked:
            out.append("\nTop jobs by priority:")
            for i, j in enumerate(ranked, 1):
                out.append(f"{i}. Machine {j['machine_id']} ({j['customer']}): "
                           f"{j['failure_mode']}, {_chf(j['priority_chf'])}"
                           f"{', Code Red' if j['code_red'] else ''}, "
                           f"{_slot(j['scheduled_start'])}")  # fmt: skip
        return "\n".join(out)

    @staticmethod
    def _situation_line(o: dict | None) -> str:
        if not o:
            return ""
        return (f"Fleet: {o['machines']} machines, {len(o['machines_down'])} down, "
                f"{len(o['machines_at_risk'])} at risk, {o['healthy_machines']} healthy.")


# --------------------------------------------------------------------------- helpers


def _quoted(task: str) -> str:
    """The dispatcher's text inside the task template."""
    parts = task.split("\n\n")
    return parts[1].strip() if len(parts) > 2 else task


def _last(results: list[tuple[str, Any]], name: str) -> Any:
    return next((r for n, r in reversed(results) if n == name), None)


def _changes(before: list[dict], after: list[dict], args: dict) -> str:
    """Schedule differences per machine between the snapshot and the re-plan."""
    old = {j["machine_id"]: j for j in before}
    new = {j["machine_id"]: j for j in after}
    lines = []
    for mid in sorted(set(old) | set(new)):
        a, b = old.get(mid), new.get(mid)
        if a and b and (a["scheduled_start"], a["technician"]) == (b["scheduled_start"],
                                                                  b["technician"]):
            continue
        if a and b:
            lines.append(f"- Machine {mid} ({b['customer']}): {_slot(a['scheduled_start'])} "
                         f"{a['technician']} → **{_slot(b['scheduled_start'])} "
                         f"{b['technician']}**")  # fmt: skip
        elif b:
            lines.append(f"- Machine {mid} ({b['customer']}): newly scheduled "
                         f"{_slot(b['scheduled_start'])}, {b['technician']}")  # fmt: skip
        else:
            lines.append(f"- Machine {mid} ({a['customer']}): no longer scheduled this week")
    if lines:
        return "\n".join(lines[:10]) + ("\n- …" if len(lines) > 10 else "")
    who = args.get("technician_name") or args.get("customer_name") or "it"
    return (f"- No visit had to move: nothing planned for {who} fell into that period. "
            "Unconfirmed visits were re-planned and their drafts renewed.")


def _message(j: dict) -> str:
    when = _slot(j.get("scheduled_start"))
    if j.get("code_red"):
        return (f"Your compressor (machine {j['machine_id']}) stopped with a fault. Our technician "
                f"{j['technician']} will be on site {when} to repair it; the visit takes about "
                f"{j['duration_h']} h. Please confirm access, or tell us if another time suits "
                "you better.")
    return (f"Our monitoring shows an early sign of '{j['failure_mode']}' on machine "
            f"{j['machine_id']}. To fix it before it stops production, {j['technician']} would "
            f"visit {when} (about {j['duration_h']} h); the parts are reserved. Please accept the "
            "slot or suggest another date.")
