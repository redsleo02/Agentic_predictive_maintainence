import { useState } from "react";
import { api, chf, type AgentRun } from "../api";
import { Loading, useData } from "../components/common";

export function Inbox({ onChange }: { onChange: () => void }) {
  const inbox = useData(() => api.inbox());
  const runs = useData(() => api.agentRuns());
  const mode = useData(() => api.agentMode());
  const [busy, setBusy] = useState<string | null>(null);
  const [result, setResult] = useState<AgentRun | null>(null);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [eventText, setEventText] = useState("");
  const [question, setQuestion] = useState("");

  const refresh = () => {
    inbox.reload();
    runs.reload();
    onChange();
  };
  const decide = async (fn: () => Promise<unknown>) => {
    await fn();
    refresh();
  };
  const runAgent = async (kind: "weekly-plan" | "event" | "ask", text?: string) => {
    setBusy(kind);
    setAgentError(null);
    try {
      setResult(await api.runAgent(kind, text));
      refresh();
    } catch (e) {
      setAgentError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <h1>Agent &amp; approvals</h1>
      <p className="subtitle">The agent proposes; you approve. Nothing is ordered or sent without your decision.</p>

      <div className="grid cols-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <h2>Ask the maintenance agent</h2>
          <div className="row" style={{ marginBottom: 12 }}>
            <button className="primary" disabled={!!busy} onClick={() => runAgent("weekly-plan")}>
              {busy === "weekly-plan" ? "Agent is working… (up to a few minutes)" : "Prepare this week's plan"}
            </button>
          </div>
          <label className="small muted">Report an event (absence, customer request, part delay)</label>
          <div className="row" style={{ marginBottom: 12 }}>
            <input type="text" value={eventText} placeholder="e.g. Lea Hoffmann called in sick for Tuesday" onChange={(e) => setEventText(e.target.value)} />
            <button disabled={!!busy || !eventText.trim()} onClick={() => runAgent("event", eventText)}>{busy === "event" ? "Working…" : "Handle event"}</button>
          </div>
          <label className="small muted">Ask a question (read-only)</label>
          <div className="row">
            <input type="text" value={question} placeholder="e.g. Why is machine 12 at the top of the list?" onChange={(e) => setQuestion(e.target.value)} />
            <button disabled={!!busy || !question.trim()} onClick={() => runAgent("ask", question)}>{busy === "ask" ? "Thinking…" : "Ask"}</button>
          </div>
          {agentError && <p className="error">{agentError}</p>}
          <p className="muted small">
            {mode.data?.demo
              ? "Demo mode (no ANTHROPIC_API_KEY on the server): a scripted agent drives the real tools, re-plans and drafts; its decisions and texts are pre-defined."
              : "Runs Claude via the backend."}
          </p>
        </div>

        <div className="card">
          <h2>{result ? `Agent answer (run ${result.run_id})` : "Recent agent runs"}</h2>
          {result ? <RunView run={result} /> : !runs.data ? <Loading error={runs.error} /> : runs.data.length === 0 ? (
            <p className="muted">No agent runs yet.</p>
          ) : (
            <table>
              <thead><tr><th>Run</th><th>Task</th><th>Started</th><th className="num">Turns</th><th>Result</th></tr></thead>
              <tbody>
                {runs.data.map((r) => (
                  <tr key={r.run_id} className="clickable" onClick={async () => setResult(await api.agentRun(r.run_id))}>
                    <td>{r.run_id}</td><td>{r.kind}</td><td>{new Date(r.started_at).toLocaleString("en-GB")}</td>
                    <td className="num">{r.turns}</td><td>{r.stop_reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {result && <button style={{ marginTop: 12 }} onClick={() => setResult(null)}>Back to run list</button>}
        </div>
      </div>

      {!inbox.data ? <Loading error={inbox.error} /> : (
        <div className="grid cols-2">
          <div className="card">
            <h2>Customer notification drafts ({inbox.data.notifications.length})</h2>
            {inbox.data.notifications.length === 0 && <p className="muted">No drafts waiting.</p>}
            {inbox.data.notifications.map((n) => (
              <div key={n.notification_id} style={{ borderTop: "1px solid var(--grid)", padding: "12px 0" }}>
                <div className="card-head">
                  <strong>{n.customer}</strong>
                  <span className={`status ${n.urgency === "critical" ? "critical" : n.urgency === "high" ? "serious" : "warning"}`}>{n.urgency}</span>
                </div>
                <div className="small muted">{n.machine} · {n.affected_part} · {n.slot} · {n.predicted_duration_h} h · {n.technician}</div>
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
              <div key={p.purchase_order_id} style={{ borderTop: "1px solid var(--grid)", padding: "12px 0" }}>
                <div className="card-head"><strong>{p.quantity}× {p.name}</strong><span>{chf(p.value_chf)}</span></div>
                <div className="small muted">{p.sku} · {p.supplier} · delivery {p.expected_delivery ?? "–"}</div>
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
      )}
    </>
  );
}

function RunView({ run }: { run: AgentRun }) {
  return (
    <>
      <div className="briefing">{run.final_text}</div>
      <p className="muted small">{run.model} · {run.turns} turns · {run.input_tokens.toLocaleString()} input / {run.output_tokens.toLocaleString()} output tokens</p>
      {run.actions && run.actions.length > 0 && (
        <details>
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
