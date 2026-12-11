import { useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { chf, customerApi, PATTERN_LABELS, pct, slotText, type ChatMessage, type CustomerNotification } from "../../api";
import { Loading, StatTile, Status, useData } from "../../components/common";
import { Markdown } from "../../components/Markdown";
import { CustomerCalendarPage } from "./CustomerCalendar";
import { CustomerSavings } from "./CustomerSavings";

const fmt = (iso: string) =>
  new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

/** Demo login: pick a customer. A real deployment derives the customer from the user's login. */
export function CustomerPicker() {
  const { data, error } = useData(() => customerApi.directory());
  return (
    <div style={{ maxWidth: 560, margin: "60px auto", padding: "0 16px" }}>
      <img className="brand-logo large" src="/brand/aerocomp-logo.png" alt="AeroComp AG" />
      <h1>Connected Care</h1>
      <p className="subtitle">Customer portal · demo login: choose your company</p>
      {!data ? <Loading error={error} /> : (
        <div className="card" style={{ padding: 6 }}>
          {data.map((c) => (
            <Link key={c.customer_id} to={`/customer/${c.customer_id}`} className="pick">
              {c.name} <span className="muted small">· {c.industry}</span>
            </Link>
          ))}
        </div>
      )}
      <p className="small muted"><Link to="/">AeroComp internal portal</Link></p>
    </div>
  );
}

export function CustomerPortal() {
  const cid = Number(useParams().cid);
  const overview = useData(() => customerApi.overview(cid), [cid]);
  const open = overview.data?.kpis.requests_awaiting_answer ?? 0;
  return (
    <div className="app">
      <aside className="sidebar">
        <img className="brand-logo" src="/brand/aerocomp-logo.png" alt="AeroComp AG" />
        <div className="brand-sub">Connected Care · {overview.data?.customer.name ?? "customer portal"}</div>
        <nav className="nav">
          <NavLink to={`/customer/${cid}`} end>My machines</NavLink>
          <NavLink to={`/customer/${cid}/savings`}>My savings</NavLink>
          <NavLink to={`/customer/${cid}/calendar`}>Calendar &amp; availability</NavLink>
          <NavLink to={`/customer/${cid}/requests`}>Maintenance requests {open > 0 && <span className="badge-count">{open}</span>}</NavLink>
        </nav>
        <p className="small muted" style={{ padding: "20px 10px" }}><Link to="/customer">Switch company (demo)</Link></p>
      </aside>
      <main>
        <Routes>
          <Route index element={<Overview cid={cid} reloadKey={overview.data?.now} />} />
          <Route path="savings" element={<CustomerSavings cid={cid} />} />
          <Route path="calendar" element={<CustomerCalendarPage cid={cid} />} />
          <Route path="requests" element={<Requests cid={cid} onChange={overview.reload} />} />
        </Routes>
      </main>
    </div>
  );
}

function Overview({ cid }: { cid: number; reloadKey?: string }) {
  const nav = useNavigate();
  const { data, error } = useData(() => customerApi.overview(cid), [cid]);
  if (!data) return <Loading error={error} />;
  const k = data.kpis;
  return (
    <>
      <h1>My machines</h1>
      <p className="subtitle">
        {data.customer.name} · {data.customer.contract_tier} service contract · response time {data.customer.sla_response_hours} h
      </p>
      {k.requests_awaiting_answer > 0 && (
        <div className="card" style={{ marginBottom: 16, borderColor: "var(--serious)" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span><strong>{k.requests_awaiting_answer} maintenance proposal{k.requests_awaiting_answer > 1 ? "s" : ""}</strong> waiting for your answer.</span>
            <button className="primary" onClick={() => nav(`/customer/${cid}/requests`)}>Review</button>
          </div>
        </div>
      )}
      <div className="card banner-good row" style={{ marginBottom: 16, justifyContent: "space-between" }}>
        <span>
          Connected Care saves you about <strong>{chf(data.value.saving_chf)} a year</strong> in lost production,{" "}
          <strong>{data.value.return_on_fee?.toFixed(1)}×</strong> your fee: {data.value.downtime_h_without - data.value.downtime_h_with} hours of downtime avoided.
        </span>
        <button onClick={() => nav(`/customer/${cid}/savings`)}>See my savings</button>
      </div>
      <div className="kpis">
        <StatTile hero label="Availability, last 30 days" value={k.availability_30d == null ? "–" : `${(k.availability_30d * 100).toFixed(1)} %`} delta="of planned operating hours without a fault stop" />
        <StatTile label="Unplanned downtime, last 30 days" value={k.unplanned_downtime_h_30d == null ? "–" : `${k.unplanned_downtime_h_30d} h`} />
        <StatTile label="Machines" value={k.machines} delta={`${k.machines_needing_attention} need attention`} />
        <StatTile label="Planned service visits" value={k.planned_visits} />
      </div>
      <div className="card table-wrap">
        <h2>Machines</h2>
        <table>
          <thead>
            <tr><th>Machine</th><th>Site</th><th>Status</th><th>Finding</th><th>Next service visit</th><th className="num">Availability (30 d)</th><th>Operating hours</th></tr>
          </thead>
          <tbody>
            {data.machines.map((m) => (
              <tr key={m.machine_id}>
                <td>#{m.machine_id} {m.model}<div className="muted small">Serial {m.serial}</div></td>
                <td className="nowrap">{m.site}</td>
                <td><Status kind={m.state_kind}>{m.state}</Status>{m.health != null && <div className="muted small">health score {Math.round(m.health)}</div>}</td>
                <td>{m.issue ?? "–"}{m.agent_note && <div className="muted small" style={{ maxWidth: 320 }}>{m.agent_note}</div>}</td>
                <td>{m.next_visit ? <><span className="nowrap">{fmt(m.next_visit.start)}</span><div className="muted small">{m.next_visit.status === "confirmed" ? "confirmed" : "proposed"}</div></> : "–"}</td>
                <td className="num">{pct(m.availability_30d)}</td>
                <td className="small">{PATTERN_LABELS[m.usage_pattern] ?? m.usage_pattern}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Assistant cid={cid} />
    </>
  );
}

function Assistant({ cid }: { cid: number }) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const send = async () => {
    const next: ChatMessage[] = [...messages, { role: "user", text: draft.trim() }];
    setMessages(next);
    setDraft("");
    setBusy(true);
    setErr(null);
    try {
      const r = await customerApi.chat(cid, next);
      setMessages([...next, { role: "assistant", text: r.reply }]);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h2>Ask the Connected Care assistant</h2>
      <p className="muted small">Questions about your machines and service visits. Requests to change a date go to our service team, who confirm them.</p>
      {messages.length > 0 && (
        <div className="chat">
          {messages.map((m, i) => <div key={i} className={`msg ${m.role}`}>{m.role === "assistant" ? <Markdown text={m.text} /> : m.text}</div>)}
          {busy && <div className="msg assistant muted">…</div>}
        </div>
      )}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (draft.trim() && !busy) send(); }}>
        <input type="text" value={draft} placeholder="e.g. Why does compressor 12 need a visit? Can it move to Friday?" onChange={(e) => setDraft(e.target.value)} />
        <button className="primary" type="submit" disabled={busy || !draft.trim()}>{busy ? "Thinking…" : "Send"}</button>
      </form>
      {err && <p className="error">{err}</p>}
    </div>
  );
}

function Requests({ cid, onChange }: { cid: number; onChange: () => void }) {
  const { data, error, reload } = useData(() => customerApi.notifications(cid), [cid]);
  const [msg, setMsg] = useState<string | null>(null);
  if (!data) return <Loading error={error} />;
  const open = data.filter((n) => n.status === "sent");
  const history = data.filter((n) => n.status !== "sent");
  const done = (text: string) => {
    setMsg(text);
    reload();
    onChange();
  };
  return (
    <>
      <h1>Maintenance requests</h1>
      <p className="subtitle">We plan service visits before a fault stops your machine. Accept the proposed slot or tell us when it does not suit you.</p>
      {msg && <div className="card" style={{ marginBottom: 16 }}>{msg}</div>}
      <h2>Waiting for your answer ({open.length})</h2>
      {open.length === 0 && <p className="muted">Nothing to answer right now.</p>}
      <div className="grid cols-2" style={{ marginBottom: 24, alignItems: "start" }}>
        {open.map((n) => <RequestCard key={n.notification_id} cid={cid} n={n} onDone={done} />)}
      </div>
      <h2>History</h2>
      <div className="card table-wrap">
        {history.length === 0 ? <p className="muted">No earlier requests.</p> : (
          <table>
            <thead><tr><th>Machine</th><th>Work</th><th>Proposed slot</th><th>Your answer</th></tr></thead>
            <tbody>
              {history.map((n) => (
                <tr key={n.notification_id}>
                  <td>{n.machine}</td><td>{n.affected_part}</td><td className="nowrap">{slotText(n.slot)}</td>
                  <td>{{ accepted: "Accepted", reschedule_requested: "Asked for another date", expired: "Replaced by a newer proposal" }[n.status] ?? n.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}

function RequestCard({ cid, n, onDone }: { cid: number; n: CustomerNotification; onDone: (msg: string) => void }) {
  const [mode, setMode] = useState<"view" | "reschedule">("view");
  const [reason, setReason] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const urgency = { critical: "critical", high: "serious", normal: "warning" }[n.urgency] as "critical" | "serious" | "warning";

  const act = async (fn: () => Promise<unknown>, okMsg: (r: unknown) => string) => {
    setBusy(true);
    setErr(null);
    try {
      onDone(okMsg(await fn()));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card">
      <div className="card-head"><strong>{n.machine}</strong><Status kind={urgency ?? "warning"}>urgency: {n.urgency}</Status></div>
      <p>{n.message}</p>
      <table className="facts">
        <tbody>
          <tr><td className="muted">Work</td><td>{n.affected_part}</td></tr>
          <tr><td className="muted">Proposed slot</td><td><strong>{slotText(n.slot)}</strong></td></tr>
          <tr><td className="muted">Expected duration</td><td>{n.predicted_duration_h} h (machine stopped)</td></tr>
          <tr><td className="muted">Technician</td><td>{n.technician ?? "–"}</td></tr>
          {n.parts.length > 0 && <tr><td className="muted">Parts</td><td className="small">{n.parts.join(", ")}</td></tr>}
        </tbody>
      </table>
      {n.needs_blackout_exception && <p className="small"><span className="tag red">Urgent: this slot is inside a period you blocked. Please confirm the exception.</span></p>}
      {mode === "view" ? (
        <div className="row" style={{ marginTop: 12 }}>
          <button className="primary" disabled={busy} onClick={() => act(() => customerApi.accept(cid, n.notification_id), () => "Thank you, the visit is confirmed.")}>Accept slot</button>
          <button disabled={busy} onClick={() => setMode("reschedule")}>Suggest another date</button>
        </div>
      ) : (
        <div style={{ marginTop: 12 }}>
          <label className="small muted">When does it not suit you? (leave empty = the proposed day)</label>
          <div className="row" style={{ margin: "4px 0 8px" }}>
            <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /> to
            <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
          </div>
          <input type="text" placeholder="Reason, e.g. large production order" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="row" style={{ marginTop: 8 }}>
            <button className="primary" disabled={busy || !reason.trim()} onClick={() => act(
              () => customerApi.reschedule(cid, n.notification_id, { reason, unavailable_from: from || undefined, unavailable_to: to || from || undefined }),
              (r) => (r as { message: string }).message,
            )}>{busy ? "Re-planning…" : "Send"}</button>
            <button disabled={busy} onClick={() => setMode("view")}>Cancel</button>
          </div>
        </div>
      )}
      {err && <p className="error">{err}</p>}
    </div>
  );
}
