import { useNavigate } from "react-router-dom";
import { api, eur, pct } from "../api";
import { RankedBars, SegmentedBar } from "../components/charts";
import { HealthStatus, Loading, StatTile, healthStatus, useData } from "../components/common";

export function Dashboard() {
  const nav = useNavigate();
  const { data, error } = useData(() => Promise.all([api.summary(), api.machines(), api.jobs()]));
  if (!data) return <Loading error={error} />;
  const [s, machines, jobs] = data;

  const counts = { critical: 0, serious: 0, warning: 0, good: 0 };
  machines.forEach((m) => (counts[healthStatus(m.p_fail_30d, m.status).kind] += 1));
  const plan = s.plan;
  const saving = plan ? plan.naive.total_cost - plan.optimized.total_cost : 0;

  const byCustomer = new Map<string, number>();
  jobs.forEach((j) => byCustomer.set(j.customer, (byCustomer.get(j.customer) ?? 0) + j.priority_eur));
  const top = [...machines]
    .filter((m) => m.status === "down" || (m.p_fail_30d ?? 0) >= 0.3)
    .sort((a, b) => (b.status === "down" ? 2 : b.p_fail_30d ?? 0) - (a.status === "down" ? 2 : a.p_fail_30d ?? 0))
    .slice(0, 8);

  return (
    <>
      <h1>Portfolio overview</h1>
      <p className="subtitle">
        Fleet status on {new Date(s.now).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}
      </p>

      <div className="kpis">
        <StatTile hero label="Fleet health (average score)" value={Math.round(s.avg_health)} delta={`${s.machines.total} machines monitored`} />
        <StatTile label="Machines down" value={s.machines.down} delta="need a corrective repair" />
        <StatTile label="Machines at risk (30 days)" value={s.machines.at_risk} delta="failure probability ≥ 50 %" />
        <StatTile label="Jobs scheduled this week" value={`${s.jobs.scheduled} / ${s.jobs.scheduled + s.jobs.unscheduled}`} delta={s.jobs.code_red ? `${s.jobs.code_red} Code Red` : "no Code Red"} />
        <StatTile label="Contract value at risk" value={eur(s.contract_value_at_risk_eur)} delta="annual value of affected customers" />
        <StatTile
          label="Expected cost of this week's plan"
          value={plan ? eur(plan.optimized.total_cost) : "–"}
          delta={plan ? `${eur(saving)} less than naive dispatching` : "no plan yet"}
          good={saving > 0}
        />
      </div>

      <div className="grid cols-2">
        <div className="card">
          <h2>Fleet status</h2>
          <p className="muted small" style={{ margin: 0 }}>At risk = P(failure within 30 days) ≥ 50 %, watch ≥ 20 %; the number next to a status is the health score (0-100).</p>
          <SegmentedBar
            parts={[
              { name: "Down", value: counts.critical, color: "var(--critical)" },
              { name: "At risk", value: counts.serious, color: "var(--serious)" },
              { name: "Watch", value: counts.warning, color: "var(--warning)", dark: true },
              { name: "Healthy", value: counts.good, color: "var(--good)" },
            ]}
          />
          <h2 style={{ marginTop: 22 }}>Machines needing attention</h2>
          <table>
            <thead>
              <tr><th>Machine</th><th>Customer</th><th>Status</th><th>Likely failure</th><th className="num">P(30 d)</th></tr>
            </thead>
            <tbody>
              {top.map((m) => (
                <tr key={m.machine_id} className="clickable" onClick={() => nav(`/machines/${m.machine_id}`)}>
                  <td>#{m.machine_id} <span className="muted small">{m.model}</span></td>
                  <td>{m.customer}</td>
                  <td><HealthStatus health={m.health} p30={m.p_fail_30d} status={m.status} /></td>
                  <td>{m.status === "down" ? "fault stop" : m.likely_failure ?? "–"}</td>
                  <td className="num">{m.status === "down" ? "–" : pct(m.p_fail_30d)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h2>Expected breakdown cost of open jobs, by customer</h2>
          {byCustomer.size ? (
            <RankedBars label="Expected breakdown cost by customer" format={eur}
                        items={[...byCustomer].map(([name, value]) => ({ name, value }))} />
          ) : (
            <p className="muted">No jobs yet. Open <a href="/jobs">Jobs</a> and run the planner.</p>
          )}
          {plan && (
            <>
              <h2 style={{ marginTop: 22 }}>This week's plan vs naive dispatching</h2>
              <table>
                <thead><tr><th>KPI</th><th className="num">Optimizer</th><th className="num">Naive</th></tr></thead>
                <tbody>
                  <tr><td>Jobs scheduled</td><td className="num">{plan.optimized.jobs_scheduled}/{plan.optimized.jobs_total}</td><td className="num">{plan.naive.jobs_scheduled}/{plan.naive.jobs_total}</td></tr>
                  <tr><td>Production stop for maintenance</td><td className="num">{plan.optimized.production_stop_h.toFixed(1)} h</td><td className="num">{plan.naive.production_stop_h.toFixed(1)} h</td></tr>
                  <tr><td>Travel</td><td className="num">{Math.round(plan.optimized.travel_km)} km</td><td className="num">{Math.round(plan.naive.travel_km)} km</td></tr>
                  <tr><td>Service cost</td><td className="num">{eur(plan.optimized.service_cost)}</td><td className="num">{eur(plan.naive.service_cost)}</td></tr>
                  <tr><td>Risk cost of waiting</td><td className="num">{eur(plan.optimized.waiting_risk_cost)}</td><td className="num">{eur(plan.naive.waiting_risk_cost)}</td></tr>
                  <tr><td><strong>Total expected cost</strong></td><td className="num"><strong>{eur(plan.optimized.total_cost)}</strong></td><td className="num">{eur(plan.naive.total_cost)}</td></tr>
                </tbody>
              </table>
            </>
          )}
        </div>
      </div>
    </>
  );
}
