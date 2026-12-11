import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, dateTime, chf, dayText, pct, type Diagnosis } from "../api";
import { LineChart } from "../components/charts";
import { HealthStatus, Loading, StatTile, Tier, useData } from "../components/common";

const UNITS: Record<string, string> = {
  discharge_pressure_bar: "bar", discharge_temp_c: "°C", oil_temp_c: "°C", ambient_temp_c: "°C",
  motor_current_a: "A", motor_winding_temp_c: "°C", vibration_rms_mm_s: "mm/s", vibration_bearing_band_g: "g",
  air_filter_dp_mbar: "mbar", separator_dp_bar: "bar", dew_point_c: "°C", load_ratio: "",
};

export function Machine() {
  const id = Number(useParams().id);
  const { data, error, reload } = useData(() => Promise.all([api.machine(id), api.telemetry(id, 21)]), [id]);
  const [waiting, setWaiting] = useState<string | null>(null);
  // After "Diagnose", poll until a newer diagnosis is stored.
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [waiting, reload]);
  useEffect(() => {
    const d = data?.[0].agent_diagnosis;
    if (waiting && d && d.created_at + d.run_id !== waiting) setWaiting(null);
  }, [data, waiting]);
  if (!data) return <Loading error={error} />;
  const [m, t] = data;
  const a = m.assessment;

  return (
    <>
      <h1>Machine #{m.machine_id} · {m.model}</h1>
      <p className="subtitle">
        Serial {m.serial} · {m.customer.name}, {m.site.city} · Connected Care ({chf(m.annual_fee_chf)} / year) · <Tier tier={m.customer.contract_tier} /> SLA · installed {dayText(m.installed)} ·{" "}
        {Math.round(m.running_hours).toLocaleString("en-GB")} running hours · {m.usage_pattern.replace(/_/g, " ")}
      </p>

      <div className="kpis">
        <StatTile label="Status" value={<HealthStatus health={a?.health ?? null} p30={a?.p_fail_30d ?? null} status={m.status} />} delta={`criticality ${m.criticality} of 3`} />
        <StatTile label="P(failure within 7 days)" value={pct(a?.p_fail_7d)} />
        <StatTile label="P(failure within 30 days)" value={pct(a?.p_fail_30d)} />
        <StatTile label="Remaining useful life" value={a?.rul_days == null ? "–" : `${Math.round(a.rul_days)} days`} delta={a?.likely_failure ?? undefined} />
        <StatTile label="Customer downtime cost" value={`${chf(m.customer.downtime_cost_chf_per_h)}/h`} delta={`SLA ${m.customer.sla_response_hours} h`} />
      </div>

      <div className="grid cols-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-head">
            <h2>Agent diagnosis</h2>
            <button disabled={!!waiting} onClick={async () => {
              setWaiting(m.agent_diagnosis ? m.agent_diagnosis.created_at + m.agent_diagnosis.run_id : "none");
              await api.diagnose(m.machine_id);
            }}>{waiting ? "Diagnosing…" : m.agent_diagnosis ? "Diagnose again" : "Diagnose with agent"}</button>
          </div>
          {m.agent_diagnosis ? <DiagnosisView d={m.agent_diagnosis} /> : <p className="muted">No agent diagnosis yet. The diagnosis agent reads the sensor history and compares it with the model.</p>}
          <h2 style={{ marginTop: 16 }}>Model output</h2>
          <p>{a?.explanation ?? "No assessment yet."}</p>
          <p className="muted small">Model: {a?.model ?? "–"}</p>
          {m.upcoming_blackouts.length > 0 && (
            <>
              <h2 style={{ marginTop: 16 }}>Customer blackout windows</h2>
              <ul>{m.upcoming_blackouts.map((b) => <li key={b.start}>{dayText(b.start)} – {dayText(b.end)}: {b.reason}</li>)}</ul>
            </>
          )}
        </div>
        <div className="card table-wrap">
          <h2>Maintenance jobs</h2>
          {m.jobs.length === 0 ? <p className="muted">No open jobs.</p> : (
            <table>
              <thead><tr><th>Job</th><th>Status</th><th>Slot</th><th>Technician</th><th>Parts</th></tr></thead>
              <tbody>
                {m.jobs.map((j) => (
                  <tr key={j.job_id}>
                    <td>{j.failure_mode}{j.code_red && <> <span className="tag red">CODE RED</span></>}{j.agent_factor && <> <span className="tag agent" title={j.agent_reason ?? ""}>agent ×{j.agent_factor.toFixed(2)}</span></>}<div className="muted small">{j.reason}</div></td>
                    <td><span className={`status ${j.status === "confirmed" || j.status === "done" ? "good" : "info"}`}>{j.status.replace(/_/g, " ")}</span></td>
                    <td className="nowrap">{dateTime(j.scheduled_start)}</td>
                    <td>{j.technician ?? "–"}</td>
                    <td className="small">{j.parts.map((p) => `${p.qty}× ${p.sku}${p.available ? "" : " (missing)"}`).join(", ") || "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      <h2>Sensor signals, last 21 days (hourly; gaps = machine stopped)</h2>
      <div className="small-multiples">
        {Object.entries(t.signals).map(([sig, values]) => (
          <LineChart key={sig} ts={t.ts} values={values} unit={UNITS[sig]}
                     title={`${t.labels[sig]}${UNITS[sig] ? ` (${UNITS[sig]})` : ""}`} />
        ))}
      </div>
    </>
  );
}

const FM_LABELS: Record<string, string> = {
  BEARING_WEAR: "Bearing wear", AIR_FILTER_CLOG: "Clogged air filter", OIL_DEGRADATION: "Lubricant degradation",
  OIL_SEPARATOR_CLOG: "Clogged oil separator", INLET_VALVE_LEAK: "Inlet valve fault", MOTOR_OVERHEAT: "Motor overheating",
  COOLER_FOULING: "Cooler fouling", DRYER_FAILURE: "Dryer fault", NONE: "No developing fault", UNCLEAR: "Unclear",
};

function DiagnosisView({ d }: { d: Diagnosis }) {
  return (
    <>
      <div className="row" style={{ gap: 8, marginBottom: 6 }}>
        <strong>{FM_LABELS[d.failure_mode] ?? d.failure_mode}</strong>
        <span className={`tag conf-${d.confidence}`}>{d.confidence} confidence</span>
        <span className="tag">{d.agrees_with_model ? "agrees with model" : "differs from model"}</span>
        {!d.is_current && <span className="tag">older than latest assessment</span>}
      </div>
      <p>{d.summary}</p>
      {d.evidence.length > 0 && <ul className="small">{d.evidence.map((e) => <li key={e}>{e}</li>)}</ul>}
      <p><strong>On site:</strong> {d.recommended_action}</p>
      <p className="small muted">Customer wording: “{d.customer_summary}” {d.run_id ? ` · run ${d.run_id}` : ""}</p>
    </>
  );
}
