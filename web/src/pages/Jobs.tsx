import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, completeJob, dateTime, chf } from "../api";
import { Loading, Tier, useData } from "../components/common";

export function Jobs() {
  const nav = useNavigate();
  const { data, error, reload } = useData(() => api.jobs());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  const replan = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.replan();
      setMsg(`Re-planned: ${r.scheduled} of ${r.jobs} jobs scheduled.`);
      reload();
    } catch (e) {
      setMsg(`Planner failed: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  if (!data) return <Loading error={error} />;
  const upcoming = data.filter((j) => ["proposed", "scheduled", "confirmed", "in_progress"].includes(j.status));
  const resolved = data.filter((j) => ["done", "cancelled"].includes(j.status));

  return (
    <>
      <h1>Maintenance jobs</h1>
      <p className="subtitle">Ranked by priority = risk × breakdown cost × contract weight</p>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="primary" onClick={replan} disabled={busy}>{busy ? "Planning…" : "Re-plan this week"}</button>
        {msg && <span className="muted">{msg}</span>}
      </div>

      <div className="card table-wrap" style={{ marginBottom: 16 }}>
        <h2>Upcoming ({upcoming.length})</h2>
        {upcoming.length === 0 ? <p className="muted">No jobs. Run the planner.</p> : (
          <table>
            <thead>
              <tr><th className="num">#</th><th>Machine / customer</th><th>Job</th><th className="num">Priority</th><th>Status</th><th>Slot</th><th>Technician</th><th>Parts</th><th></th></tr>
            </thead>
            <tbody>
              {upcoming.map((j, i) => (
                <tr key={j.job_id} className="clickable" onClick={() => nav(`/machines/${j.machine_id}`)}>
                  <td className="num">{i + 1}</td>
                  <td>#{j.machine_id} · {j.customer}<div className="muted small">{j.site} · <Tier tier={j.contract_tier} /></div></td>
                  <td>
                    {j.failure_mode} {j.code_red && <span className="tag red">CODE RED</span>}
                    {j.needs_customer_approval && <> <span className="tag">blackout: needs customer OK</span></>}
                    {j.agent_factor && <> <span className="tag agent" title={j.agent_reason ?? ""}>agent ×{j.agent_factor.toFixed(2)}</span></>}
                    <div className="muted small clamp" style={{ maxWidth: 420 }} title={j.reason ?? undefined}>{j.reason}</div>
                  </td>
                  <td className="num nowrap">{chf(j.priority_chf)}</td>
                  <td>{j.status === "proposed" ? <span className="status serious">not scheduled</span>
                    : j.status === "confirmed" ? <span className="status good">confirmed</span> : <span className="status info">{j.status.replace(/_/g, " ")}</span>}</td>
                  <td className="nowrap">{dateTime(j.scheduled_start)}<div className="muted small">{j.duration_h} h</div></td>
                  <td className="nowrap">{j.technician ?? "–"}</td>
                  <td className="small">{j.parts.map((p) => `${p.qty}× ${p.sku}${p.available ? "" : " (missing)"}`).join(", ") || "–"}</td>
                  <td>{j.status !== "proposed" && (
                    <button onClick={async (e) => { e.stopPropagation(); await completeJob(j.job_id); reload(); }}>Mark done</button>
                  )}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2>Resolved ({resolved.length})</h2>
        {resolved.length === 0 ? <p className="muted">No resolved jobs yet. Use “Mark done” when a technician has finished a job.</p> : (
          <table>
            <thead><tr><th>Machine</th><th>Customer</th><th>Job</th><th>Slot</th><th>Technician</th><th>Status</th></tr></thead>
            <tbody>{resolved.map((j) => <tr key={j.job_id}><td>#{j.machine_id}</td><td>{j.customer}</td><td>{j.failure_mode}</td><td>{dateTime(j.scheduled_start)}</td><td>{j.technician ?? "–"}</td><td>{j.status}</td></tr>)}</tbody>
          </table>
        )}
      </div>
    </>
  );
}
