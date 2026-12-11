import { useEffect, useState } from "react";
import { api, chf, dayText, slotText, type AgentRun } from "../api";
import { Loading, Status, useData } from "../components/common";
import { Markdown } from "../components/Markdown";

const ROLE_LABELS: Record<string, string> = {
  coordinator: "Coordinator",
  diagnosis: "Diagnosis agent",
  parts: "Parts agent",
  customer_comms: "Communication agent",
  customer_chat: "Customer assistant",
};

const TRIGGER_LABELS: Record<string, string> = {
  manual: "started by dispatcher",
  customer_reschedule: "customer declined a slot",
  parts_delivery: "SAP parts delivery",
  customer_request: "customer request",
  customer_portal: "customer portal chat",
  assessment: "new health assessment",
};

export function Inbox({ onChange }: { onChange: () => void }) {
  const inbox = useData(() => api.inbox());
  const runs = useData(() => api.agentRuns());
  const status = useData(() => api.agentStatus());
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<AgentRun | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [eventText, setEventText] = useState("");
  const [question, setQuestion] = useState("");

  const refresh = () => {
    inbox.reload();
    runs.reload();
    status.reload();
    onChange();
  };
  const active = (status.data?.running.length ?? 0) + (status.data?.queued ?? 0) > 0;

  // Follow background runs live; refresh approvals once they finish.
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => {
      runs.reload();
      status.reload();
      inbox.reload();
    }, 4000);
    return () => {
      clearInterval(t);
      onChange();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  const decide = async (fn: () => Promise<unknown>) => {
    await fn();
    refresh();
  };
  const runAgent = async (kind: "weekly-plan" | "event" | "ask", text?: string) => {
    setBusy(kind);
    setAgentError(null);
    try {
      const r = await api.runAgent(kind, text);
      if (!r.queued) setResult(r);
      else setResult(null);
      if (kind === "event") setEventText("");
      refresh();
    } catch (e) {
      setAgentError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const open = async (id: number) => setResult(await api.agentRun(id));

  const all = runs.data ?? [];
  const top = all.filter((r) => r.parent_id == null || !all.some((p) => p.run_id === r.parent_id));
  const children = (id: number) => all.filter((r) => r.parent_id === id).sort((a, b) => a.run_id - b.run_id);

  return (
    <>
      <h1>Agent &amp; approvals</h1>
      <p className="subtitle">
        A coordinator agent works with diagnosis, parts and communication agents. Events start it automatically
        {status.data && !status.data.triggers_enabled && " (automatic runs are switched off: APM_AGENT_TRIGGERS=0)"}.
        It proposes; you approve. Nothing is ordered or sent without your decision.
      </p>

      <div className="grid agent-top" style={{ marginBottom: 16 }}>
        <div className="card">
          <h2>Give the agent a task</h2>
          <div className="row" style={{ marginBottom: 12 }}>
            <button className="primary" disabled={!!busy} onClick={() => runAgent("weekly-plan")}>
              {busy === "weekly-plan" ? "Queuing…" : "Prepare this week's plan"}
            </button>
            {active && <span className="small muted"><span className="pulse" /> agent working ({status.data?.running.length} running, {status.data?.queued} queued)</span>}
          </div>
          <label className="field-label">Report an event (absence, customer request, part delay)</label>
          <div className="row" style={{ marginBottom: 12 }}>
            <input type="text" value={eventText} placeholder="e.g. Jonas Becker called in sick for Tuesday" onChange={(e) => setEventText(e.target.value)} />
            <button disabled={!!busy || !eventText.trim()} onClick={() => runAgent("event", eventText)}>{busy === "event" ? "Queuing…" : "Handle event"}</button>
          </div>
          <label className="field-label">Ask a question (read-only)</label>
          <div className="row">
            <input type="text" value={question} placeholder="e.g. Why is machine 19 at the top of the list?" onChange={(e) => setQuestion(e.target.value)} />
            <button disabled={!!busy || !question.trim()} onClick={() => runAgent("ask", question)}>{busy === "ask" ? "Thinking…" : "Ask"}</button>
          </div>
          {agentError && <p className="error">{agentError}</p>}
          {status.data?.last_error && <p className="error small">Last background error: {status.data.last_error}</p>}
          <p className="muted small">Runs Claude via the backend, signed in with <code>ant auth login</code> (or ANTHROPIC_API_KEY) on the server.</p>
        </div>

        <div className="card">
          <h2>{result ? `${ROLE_LABELS[result.role] ?? result.kind} · run ${result.run_id}` : "Agent timeline"}</h2>
          {result ? (
            <>
              <RunView run={result} />
              {children(result.run_id).length > 0 && (
                <p className="small">Sub-agents: {children(result.run_id).map((c) => (
                  <button key={c.run_id} className="link" onClick={() => open(c.run_id)}>{ROLE_LABELS[c.role] ?? c.role} #{c.run_id}</button>
                ))}</p>
              )}
              <button style={{ marginTop: 12 }} onClick={() => setResult(null)}>Back to timeline</button>
            </>
          ) : !runs.data ? <Loading error={runs.error} /> : top.length === 0 ? (
            <p className="muted">No agent runs yet.</p>
          ) : (
            <div className="timeline">
              {top.map((r) => (
                <div key={r.run_id} className="tl-run">
                  <RunLine run={r} onOpen={open} />
                  {children(r.run_id).map((c) => <RunLine key={c.run_id} run={c} onOpen={open} />)}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {!inbox.data ? <Loading error={inbox.error} /> : (
        <>
          {inbox.data.requests.length > 0 && (
            <div className="card" style={{ marginBottom: 16 }}>
              <h2>Customer requests ({inbox.data.requests.length})</h2>
              {inbox.data.requests.map((r) => (
                <div key={r.request_id} className="item">
                  <div className="card-head">
                    <strong>{r.customer}{r.machine_id ? ` · machine #${r.machine_id}` : ""}</strong>
                    <span className="small muted">{new Date(r.created_at).toLocaleString("en-GB")} · via {r.source.replace(/_/g, " ")}</span>
                  </div>
                  <p>{r.text}{r.preferred_dates && <span className="muted"> · dates: {r.preferred_dates}</span>}</p>
                  <div className="row">
                    {r.status === "open" ? (
                      <button className="primary" onClick={() => decide(() => api.decideRequest(r.request_id, "agent"))}>Hand to agent</button>
                    ) : <span className="tag">handed to agent</span>}
                    <button onClick={() => decide(() => api.decideRequest(r.request_id, "done"))}>Mark done</button>
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="grid cols-2" style={{ alignItems: "start" }}>
            <div className="card">
              <h2>Customer notification drafts ({inbox.data.notifications.length})</h2>
              {inbox.data.notifications.length === 0 && <p className="muted">No drafts waiting.</p>}
              {inbox.data.notifications.map((n) => (
                <div key={n.notification_id} className="item">
                  <div className="card-head">
                    <strong>{n.customer}</strong>
                    <Status kind={n.urgency === "critical" ? "critical" : n.urgency === "high" ? "serious" : "warning"}><span className="cap">{n.urgency}</span></Status>
                  </div>
                  <div className="small muted">{n.machine} · {n.affected_part}</div>
                  <div className="small slot">{slotText(n.slot)} · {n.predicted_duration_h} h · {n.technician}</div>
                  {n.needs_blackout_exception && <div className="small"><span className="tag red">inside customer blackout: explicit OK needed</span></div>}
                  <p>{n.message}</p>
                  <div className="row">
                    <button className="primary" onClick={() => decide(() => api.decideNotification(n.notification_id, "approve"))}>Approve &amp; send</button>
                    <button onClick={() => decide(() => api.decideNotification(n.notification_id, "reject"))}>Discard</button>
                  </div>
                </div>
              ))}
            </div>
            <div className="card">
              <h2>Purchase order proposals ({inbox.data.purchase_orders.length})</h2>
              {inbox.data.purchase_orders.length === 0 && <p className="muted">No orders waiting.</p>}
              {inbox.data.purchase_orders.map((p) => (
                <div key={p.purchase_order_id} className="item">
                  <div className="card-head"><strong>{p.quantity}× {p.name}</strong><strong className="nowrap">{chf(p.value_chf)}</strong></div>
                  <div className="small muted">{p.sku} · {p.supplier} · delivery {dayText(p.expected_delivery)}</div>
                  <p>{p.reason}</p>
                  <div className="row">
                    <button className="primary" onClick={() => decide(() => api.decideOrder(p.purchase_order_id, "approve"))}>Approve</button>
                    <button onClick={() => decide(() => api.decideOrder(p.purchase_order_id, "reject"))}>Reject</button>
                  </div>
                </div>
              ))}
              {inbox.data.blackout_exceptions.length > 0 && (
                <>
                  <h2 style={{ marginTop: 16 }}>Code Red jobs inside customer blackouts</h2>
                  <ul>{inbox.data.blackout_exceptions.map((b) => <li key={b.job_id}>Machine #{b.machine_id}, {b.start ? new Date(b.start).toLocaleString("en-GB") : "–"}</li>)}</ul>
                </>
              )}
            </div>
          </div>
        </>
      )}
    </>
  );
}

// Line icons, 16 × 16 grid.
const ROLE_ICONS: Record<string, string> = {
  coordinator: "M8 5.5v2.5M8 8l-4 3M8 8l4 3M9.5 4a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0zM5 12a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0zM14 12a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0z",
  diagnosis: "M1.5 8.5h3l2-5 3 9 2-4h3",
  parts: "M8 1.8l5.5 3v6.4L8 14.2l-5.5-3V4.8zM2.5 4.8L8 7.8l5.5-3M8 7.8v6.4",
  customer_comms: "M2 3.5h12v9H2zM2 4l6 5 6-5",
  customer_chat: "M2.5 3h11v7.5H7L4 13.2v-2.7H2.5z",
};

const STATE_LABELS: Record<string, string> = { running: "Working", done: "Done", error: "Failed" };

/** First sentence of the result, without headings and Markdown marks. */
function firstText(text: string): string {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const body = lines.find((l) => !/^#/.test(l) && !/^\*\*[^*]+\*\*:?$/.test(l)) ?? lines[0] ?? "";
  return body.replace(/[*#`]/g, "").replace(/^[-•]\s+/, "").trim();
}

function RunLine({ run, onOpen }: { run: AgentRun; onOpen: (id: number) => void }) {
  const state = run.running ? "running" : run.stop_reason === "error" ? "error" : run.stop_reason === "end_turn" ? "done" : run.stop_reason ?? "";
  const summary = firstText(run.final_text ?? "");
  const top = run.parent_id == null;
  return (
    <div className={`tl-line${top ? " top" : ""}`} onClick={() => onOpen(run.run_id)}>
      <span className={`tl-icon ${run.role}`}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d={ROLE_ICONS[run.role] ?? ROLE_ICONS.coordinator} /></svg>
      </span>
      <div className="tl-body">
        <div className="tl-head">
          <strong>{ROLE_LABELS[run.role] ?? run.role}</strong>
          {top && <span className="tl-sub"><span className="cap">{run.kind.replace(/_/g, " ")}</span> · {TRIGGER_LABELS[run.trigger] ?? run.trigger}</span>}
          <span className={`tl-state ${state}`}>{run.running && <span className="pulse" />}{STATE_LABELS[state] ?? state.replace(/_/g, " ")}</span>
        </div>
        {!run.running && summary && <div className="tl-text">{summary}</div>}
        <div className="tl-meta">
          {new Date(`${run.started_at}Z`).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })} · run {run.run_id} · {run.tool_count} tool calls · {run.model}
        </div>
      </div>
    </div>
  );
}

function RunView({ run }: { run: AgentRun }) {
  return (
    <>
      <Markdown text={run.final_text ?? (run.running ? "Working…" : "")} />
      <p className="muted small">{run.model} · {run.turns} turns · {run.input_tokens.toLocaleString()} input / {run.output_tokens.toLocaleString()} output tokens</p>
      {run.actions && run.actions.length > 0 && (
        <details className="tools">
          <summary>{run.actions.length} tool calls</summary>
          {run.actions.map((a) => (
            <div key={a.seq} style={{ marginTop: 8 }}>
              <div className="small"><strong>{a.seq}. {a.tool}</strong> {JSON.stringify(a.input)} {a.is_error && <span className="error">error</span>}</div>
              <pre className="tool">{a.output}</pre>
            </div>
          ))}
        </details>
      )}
    </>
  );
}
