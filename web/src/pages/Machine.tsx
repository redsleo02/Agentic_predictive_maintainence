import { useParams } from "react-router-dom";
import { api, dateTime, chf, pct } from "../api";
import { LineChart } from "../components/charts";
import { Contract, HealthStatus, Loading, StatTile, Tier, useData } from "../components/common";

const UNITS: Record<string, string> = {
  discharge_pressure_bar: "bar", discharge_temp_c: "°C", oil_temp_c: "°C", ambient_temp_c: "°C",
  motor_current_a: "A", motor_winding_temp_c: "°C", vibration_rms_mm_s: "mm/s", vibration_bearing_band_g: "g",
  air_filter_dp_mbar: "mbar", separator_dp_bar: "bar", dew_point_c: "°C", load_ratio: "",
};

export function Machine() {
  const id = Number(useParams().id);
  const { data, error } = useData(() => Promise.all([api.machine(id), api.telemetry(id, 21)]), [id]);
  if (!data) return <Loading error={error} />;
  const [m, t] = data;
  const a = m.assessment;

  return (
    <>
      <h1>Machine #{m.machine_id} · {m.model}</h1>
      <p className="subtitle">
        Serial {m.serial} · {m.customer.name}, {m.site.city} · <Contract contract={m.service_contract} /> ({chf(m.annual_fee_chf)} / year) · <Tier tier={m.customer.contract_tier} /> SLA · installed {m.installed} ·{" "}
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
          <h2>Assessment</h2>
          <p>{a?.explanation ?? "No assessment yet."}</p>
          <p className="muted small">Model: {a?.model ?? "–"}</p>
          {m.upcoming_blackouts.length > 0 && (
            <>
              <h2 style={{ marginTop: 16 }}>Customer blackout windows</h2>
              <ul>{m.upcoming_blackouts.map((b) => <li key={b.start}>{b.start} – {b.end}: {b.reason}</li>)}</ul>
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
                    <td>{j.failure_mode}{j.code_red && <> <span className="tag red">CODE RED</span></>}<div className="muted small">{j.reason}</div></td>
                    <td>{j.status}</td>
                    <td>{dateTime(j.scheduled_start)}</td>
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
