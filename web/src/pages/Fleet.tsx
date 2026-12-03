import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, chf, pct } from "../api";
import { MapView, type MapPoint } from "../components/MapView";
import { Contract, HealthStatus, Loading, Tier, healthStatus, useData } from "../components/common";

const STATUS_COLOR = { critical: "#dc3c3d", serious: "#f18a59", warning: "#fbb315", good: "#0aac23" };
const RANK = { critical: 0, serious: 1, warning: 2, good: 3 };

export function Fleet() {
  const nav = useNavigate();
  const { data, error } = useData(() => Promise.all([api.machines(), api.customers()]));
  const [customer, setCustomer] = useState<number | "all">("all");

  const points = useMemo<MapPoint[]>(() => {
    if (!data) return [];
    // One marker per site, colored by its worst machine.
    const sites = new Map<string, { lat: number; lon: number; worst: keyof typeof RANK; lines: string[]; count: number }>();
    data[0].forEach((m) => {
      const key = `${m.customer}|${m.city}`;
      const s = healthStatus(m.p_fail_30d, m.status);
      const site = sites.get(key) ?? { lat: m.lat, lon: m.lon, worst: "good", lines: [`${m.customer} – ${m.city}`], count: 0 };
      if (RANK[s.kind] < RANK[site.worst]) site.worst = s.kind;
      site.count += 1;
      if (s.kind !== "good") site.lines.push(`#${m.machine_id}: ${s.label}${m.likely_failure ? ` (${m.likely_failure})` : ""}`);
      sites.set(key, site);
    });
    // Sites in the same city are offset slightly so both stay visible.
    const seen = new Map<string, number>();
    return [...sites].map(([key, s]) => {
      const city = key.split("|")[1];
      const n = seen.get(city) ?? 0;
      seen.set(city, n + 1);
      return {
        key, lat: s.lat + n * 0.06, lon: s.lon + n * 0.06, color: STATUS_COLOR[s.worst],
        radius: 6 + Math.sqrt(s.count) * 2,
        label: `${s.lines.join("\n")}\n${s.count} machine(s)`,
      };
    });
  }, [data]);

  if (!data) return <Loading error={error} />;
  const [machines, customers] = data;
  const shown = machines
    .filter((m) => customer === "all" || m.customer_id === customer)
    .sort((a, b) => (a.status === "down" ? -1 : 0) - (b.status === "down" ? -1 : 0) || (b.p_fail_30d ?? 0) - (a.p_fail_30d ?? 0));

  return (
    <>
      <h1>Fleet &amp; customers</h1>
      <p className="subtitle">{machines.length} machines at {points.length} sites, {customers.length} customers</p>

      <div className="grid split" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-head"><h2>Sites</h2>
            <div className="legend">
              {(["critical", "serious", "warning", "good"] as const).map((k) => (
                <span key={k}><i style={{ background: STATUS_COLOR[k], borderRadius: "50%" }} />
                  {{ critical: "Down", serious: "At risk", warning: "Watch", good: "Healthy" }[k]}</span>
              ))}
            </div>
          </div>
          <MapView points={points} />
          <p className="muted small">Marker color = worst machine at the site; size = number of machines.</p>
        </div>
        <div className="card table-wrap">
          <h2>Customers</h2>
          <table>
            <thead>
              <tr><th>Customer</th><th>Tier</th><th className="num">Contract value / yr</th><th className="num">Machines</th><th className="num">of which AaaS</th><th className="num">Down</th><th className="num">At risk</th><th className="num">Ø health</th><th className="num">Open jobs</th></tr>
            </thead>
            <tbody>
              {customers.map((c) => (
                <tr key={c.customer_id} className="clickable" onClick={() => setCustomer(customer === c.customer_id ? "all" : c.customer_id)}
                    style={customer === c.customer_id ? { background: "var(--series-1-wash)" } : undefined}>
                  <td>{c.name}<div className="muted small">{c.industry} · SLA {c.sla_response_hours} h · {chf(c.downtime_cost_chf_per_h)}/h downtime</div></td>
                  <td><Tier tier={c.contract_tier} /></td>
                  <td className="num">{chf(c.annual_contract_value_chf)}</td>
                  <td className="num">{c.machines}</td>
                  <td className="num">{c.machines_aaas || "–"}</td>
                  <td className="num">{c.machines_down || "–"}</td>
                  <td className="num">{c.machines_at_risk || "–"}</td>
                  <td className="num">{c.avg_health == null ? "–" : Math.round(c.avg_health)}</td>
                  <td className="num">{c.open_jobs || "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small">Click a customer to filter the machine list.</p>
        </div>
      </div>

      <div className="card table-wrap">
        <div className="card-head">
          <h2>Machines {customer !== "all" && <>· {customers.find((c) => c.customer_id === customer)?.name} <button onClick={() => setCustomer("all")}>show all</button></>}</h2>
        </div>
        <table>
          <thead>
            <tr><th>Machine</th><th>Customer / site</th><th>Contract</th><th>Status</th><th>Likely failure</th><th className="num">P(7 d)</th><th className="num">P(30 d)</th><th className="num">RUL</th><th>Usage</th><th className="num">Criticality</th></tr>
          </thead>
          <tbody>
            {shown.map((m) => (
              <tr key={m.machine_id} className="clickable" onClick={() => nav(`/machines/${m.machine_id}`)}>
                <td>#{m.machine_id}<div className="muted small">{m.model}</div></td>
                <td>{m.customer}<div className="muted small">{m.city}</div></td>
                <td><Contract contract={m.service_contract} /></td>
                <td><HealthStatus health={m.health} p30={m.p_fail_30d} status={m.status} /></td>
                <td>{m.status === "down" ? "fault stop" : (m.p_fail_30d ?? 0) >= 0.2 ? m.likely_failure ?? "–" : "–"}</td>
                <td className="num">{pct(m.p_fail_7d)}</td>
                <td className="num">{pct(m.p_fail_30d)}</td>
                <td className="num">{m.rul_days == null ? "–" : `${Math.round(m.rul_days)} d`}</td>
                <td>{m.usage_pattern.replace(/_/g, " ")}</td>
                <td className="num">{m.criticality}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
