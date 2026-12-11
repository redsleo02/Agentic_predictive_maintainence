import { useState } from "react";
import { customerApi, PATTERN_LABELS } from "../../api";
import { Loading, useData } from "../../components/common";

const DAY = 1440;

export function CustomerCalendarPage({ cid }: { cid: number }) {
  const { data, error, reload } = useData(() => customerApi.calendar(cid, 14), [cid]);
  if (!data) return <Loading error={error} />;
  const start = new Date(data.start);
  const days = Array.from({ length: data.days }, (_, d) => new Date(start.getTime() + d * 86_400_000));

  return (
    <>
      <h1>Calendar &amp; availability</h1>
      <p className="subtitle">Next two weeks: your operating hours, blocked periods and our service visits</p>
      <div className="legend" style={{ marginBottom: 10 }}>
        <span><i style={{ background: "var(--series-1-wash)", border: "1px solid var(--series-1)" }} />operating hours</span>
        <span><i style={{ background: "repeating-linear-gradient(45deg, var(--axis) 0 2px, transparent 2px 5px)" }} />blocked by you</span>
        <span><i style={{ background: "var(--series-1)" }} />service visit</span>
      </div>
      <div className="card table-wrap" style={{ marginBottom: 16 }}>
        <div className="cal" style={{ ["--days" as string]: data.days }}>
          <div className="head">Machine</div>
          {days.map((d) => (
            <div key={d.toISOString()} className={`head${d.getDay() === 0 || d.getDay() === 6 ? " weekend" : ""}`}>
              {d.toLocaleDateString("en-GB", { weekday: "short" })}<br />{d.toLocaleDateString("en-GB", { day: "2-digit", month: "2-digit" })}
            </div>
          ))}
          {data.machines.map((m) => (
            <MachineRow key={m.machine_id} m={m} days={days} start={start} data={data} />
          ))}
        </div>
      </div>
      <div className="grid cols-2">
        <BlockForm cid={cid} machines={data.machines} onDone={reload} />
        <UsageForm cid={cid} machines={data.machines} onDone={reload} />
      </div>
    </>
  );
}

function MachineRow({ m, days, start, data }: {
  m: { machine_id: number; name: string; site: string; operating: [number, number][] };
  days: Date[];
  start: Date;
  data: { blackouts: { start: string; end: string; reason: string; machine_id: number | null }[]; visits: { machine_id: number; start: string; end: string; status: string; work: string }[] };
}) {
  return (
    <>
      <div className="mname"><strong>{m.name}</strong><div className="muted small">{m.site}</div></div>
      {days.map((d, i) => {
        const dayStart = i * DAY;
        const ops = m.operating
          .map(([a, b]) => [Math.max(a, dayStart), Math.min(b, dayStart + DAY)] as const)
          .filter(([a, b]) => b > a);
        const blocked = data.blackouts.find((b) => (b.machine_id == null || b.machine_id === m.machine_id) && new Date(b.start) <= d && new Date(b.end) > d);
        const visits = data.visits.filter((v) => v.machine_id === m.machine_id && new Date(v.start).toDateString() === d.toDateString());
        const pos = (iso: string) => ((new Date(iso).getTime() - start.getTime()) / 60000 - dayStart) / DAY * 100;
        return (
          <div key={d.toISOString()} className={`day${blocked ? " blocked" : ""}`} title={blocked ? `Blocked: ${blocked.reason}` : undefined}>
            <div className="strip">
              {ops.map(([a, b]) => (
                <span key={a} className="op" style={{ left: `${((a - dayStart) / DAY) * 100}%`, width: `${((b - a) / DAY) * 100}%` }} />
              ))}
              {visits.map((v) => (
                <span key={v.start} className="svc" style={{ left: `${pos(v.start)}%`, width: `${Math.max(pos(v.end) - pos(v.start), 3)}%` }} />
              ))}
            </div>
            {visits.map((v) => (
              <div key={v.start} className="small" style={{ marginTop: 3 }}>
                {new Date(v.start).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })} {v.status === "confirmed" ? "✓" : "?"}
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}

function BlockForm({ cid, machines, onDone }: { cid: number; machines: { machine_id: number; name: string }[]; onDone: () => void }) {
  const blackouts = useData(() => customerApi.calendar(cid, 365).then((c) => c.blackouts), [cid]);
  const [form, setForm] = useState({ start_date: "", end_date: "", reason: "", machine: "" });
  const [err, setErr] = useState<string | null>(null);
  const submit = async () => {
    setErr(null);
    try {
      await customerApi.addBlackout(cid, { start_date: form.start_date, end_date: form.end_date || form.start_date, reason: form.reason, machine_id: form.machine ? Number(form.machine) : null });
      setForm({ start_date: "", end_date: "", reason: "", machine: "" });
      blackouts.reload();
      onDone();
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <div className="card">
      <h2>Block a period</h2>
      <p className="muted small">No maintenance in this period, e.g. during large orders or audits. Only an imminent critical failure can lead to an exception request.</p>
      <div className="row" style={{ marginBottom: 8 }}>
        <input type="date" value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} /> to
        <input type="date" value={form.end_date} onChange={(e) => setForm({ ...form, end_date: e.target.value })} />
        <select value={form.machine} onChange={(e) => setForm({ ...form, machine: e.target.value })}>
          <option value="">all machines</option>
          {machines.map((m) => <option key={m.machine_id} value={m.machine_id}>{m.name}</option>)}
        </select>
      </div>
      <div className="row">
        <input type="text" placeholder="Reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} />
        <button className="primary" disabled={!form.start_date || !form.reason.trim()} onClick={submit}>Block</button>
      </div>
      {err && <p className="error">{err}</p>}
      <h2 style={{ marginTop: 16 }}>Blocked periods</h2>
      {!blackouts.data ? <Loading error={blackouts.error} /> : blackouts.data.length === 0 ? <p className="muted">None.</p> : (
        <table>
          <tbody>
            {blackouts.data.map((b) => (
              <tr key={b.blackout_id}>
                <td>{new Date(b.start).toLocaleDateString("en-GB")} – {new Date(new Date(b.end).getTime() - 1).toLocaleDateString("en-GB")}</td>
                <td>{b.machine_id ? `#${b.machine_id}` : b.site ?? "all machines"}</td>
                <td>{b.reason}</td>
                <td className="num"><button onClick={async () => { await customerApi.deleteBlackout(cid, b.blackout_id); blackouts.reload(); onDone(); }}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function UsageForm({ cid, machines, onDone }: { cid: number; machines: { machine_id: number; name: string; pattern: string }[]; onDone: () => void }) {
  const [saved, setSaved] = useState<number | null>(null);
  return (
    <div className="card">
      <h2>Standard operating hours</h2>
      <p className="muted small">We plan service visits outside these hours whenever possible.</p>
      <table>
        <tbody>
          {machines.map((m) => (
            <tr key={m.machine_id}>
              <td>{m.name}</td>
              <td className="num">
                <select value={m.pattern} onChange={async (e) => { await customerApi.setUsage(cid, m.machine_id, e.target.value); setSaved(m.machine_id); onDone(); }}>
                  {Object.entries(PATTERN_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
                {saved === m.machine_id && <span className="small muted"> saved</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
