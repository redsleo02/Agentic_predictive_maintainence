import { api, chf, dayText, type Kpi } from "../api";
import { Sparkline } from "../components/charts";
import { Loading, useData } from "../components/common";

type Spec = {
  name: string;
  unit?: string;
  format: (v: number) => string;
  /** Dashed reference line: today's value, or a fixed target. */
  reference?: { value: number; label: string };
  /** Fixed ends of the trend axis, so that small changes do not look large. */
  range?: [number, number];
  note: (k: Kpi) => string;
  trendLabel?: string;
};

const pct0 = (v: number) => `${Math.round(v * 100)} %`;
const signed = (v: number, digits = 0) => `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(digits)}`;

const SPECS: Record<Kpi["key"], Spec> = {
  availability: {
    name: "Availability", format: (v) => `${(v * 100).toFixed(2)} %`,
    range: [0.99, 1],
    note: (k) => `today ${(k.today! * 100).toFixed(2)} %`,
  },
  breakdowns: {
    name: "Breakdowns", unit: "per machine and year", format: (v) => v.toFixed(2), range: [0, 0],
    note: (k) => `today ${k.today!.toFixed(2)}`,
  },
  lost_production: {
    name: "Lost production", unit: "per machine and year", format: chf, range: [0, 0],
    note: (k) => `today ${chf(k.today!)}`,
  },
  service_cost: {
    name: "Service cost", unit: "per machine and year", format: chf, range: [0, 0],
    note: (k) => `today ${chf(k.today!)}`,
  },
  warning_time: {
    name: "Warning time", unit: "median, before the failure", format: (v) => `${Math.round(v)} days`,
    reference: { value: 3, label: "3 days needed" }, range: [0, 30],
    note: (k) => `${pct0(k.share_3d ?? 0)} at least 3 days ahead`,
  },
  false_alarms: {
    name: "False alarms", unit: "visits without a fault", format: pct0, range: [0, 1],
    note: (k) => `${k.counts?.[0]} of ${k.counts?.[1]} visits`,
  },
  plan_cost: {
    name: "Plan cost", unit: "compared with naive dispatching", format: (v) => `${signed(v * 100)} %`,
    reference: { value: 0, label: "naive" }, range: [-0.15, 0],
    note: (k) => `over ${k.weeks} weeks`, trendLabel: "Last 4 weeks",
  },
};

const ICONS = {
  customer: "M5.8 7.2a2.3 2.3 0 1 0 0-4.6a2.3 2.3 0 0 0 0 4.6zM1.8 13.2c0-2.4 1.6-3.9 4-3.9s4 1.5 4 3.9M10.6 7a2 2 0 1 0-.4-3.9M11 9.4c1.9.1 3.2 1.5 3.2 3.5",
  aerocomp: "M2.5 13.5h11M3.5 13.5V8.5h2.6v5M6.7 13.5v-11h2.6v11M9.9 13.5V6h2.6v7.5",
  agent: "M9 1.8L3.5 9h4L7 14.2L12.5 7h-4z",
};

const GROUPS: { key: Kpi["group"]; title: string; reported: { name: string; what: string }[] }[] = [
  { key: "customer", title: "Customer", reported: [] },
  {
    key: "aerocomp", title: "AeroComp", reported: [
      { name: "Recurring revenue", what: "Share of company revenue" },
      { name: "EBIT margin", what: "Result of the whole company" },
    ],
  },
  { key: "agent", title: "Agent", reported: [] },
];

/** Change against today, e.g. "−83 %" or "+0.75 pts". */
function change(k: Kpi): string | null {
  if (k.today == null) return null;
  if (k.key === "availability") return `${signed((k.value - k.today) * 100, 2)} pts`;
  return `${signed((k.value / k.today - 1) * 100)} %`;
}

function KpiCard({ k }: { k: Kpi }) {
  const spec = SPECS[k.key];
  const delta = change(k);
  const better = k.today == null || (k.better === "up" ? k.value > k.today : k.value < k.today);
  const last = k.trend[k.trend.length - 1];
  return (
    <div className="card kpi">
      <div className="kpi-top">
        <div>
          <div className="kpi-name">{spec.name}</div>
          {spec.unit && <div className="muted small">{spec.unit}</div>}
        </div>
        {delta && <span className={`kpi-delta ${better ? "good" : "bad"}`}>{delta}</span>}
      </div>
      <div className="kpi-figure">
        <span className="kpi-value">{spec.format(k.value)}</span>
        <span className="muted small">{spec.note(k)}</span>
      </div>
      <Sparkline
        dates={k.dates} values={k.trend} format={spec.format} range={spec.range}
        reference={spec.reference ?? (k.today == null ? undefined : { value: k.today, label: "today" })}
        label={`${spec.name}, trend over the last 30 days`}
      />
      <div className="kpi-foot">
        <span>{spec.trendLabel ?? "Last 30 days"}</span>
        <strong>{last == null ? "–" : spec.format(last)}</strong>
      </div>
    </div>
  );
}

export function Kpis() {
  const { data, error } = useData(() => api.kpis());
  if (!data) return <Loading error={error} />;
  return (
    <>
      <h1>KPI board</h1>
      <p className="subtitle">
        Connected Care compared with today's service (repair after a breakdown) · {data.machines} machines, {data.weeks} weeks up to {dayText(data.as_of)} · simulated data
      </p>
      <div className="kpi-board">
        {GROUPS.map((g) => (
          <section key={g.key} className={`kpi-group ${g.key}`}>
            <header>
              <span className="kpi-icon"><svg viewBox="0 0 16 16" aria-hidden="true"><path d={ICONS[g.key]} /></svg></span>
              <h2>{g.title}</h2>
            </header>
            {data.kpis.filter((k) => k.group === g.key).map((k) => <KpiCard key={k.key} k={k} />)}
            {g.reported.map((r) => (
              <div key={r.name} className="card kpi reported">
                <div>
                  <div className="kpi-name">{r.name}</div>
                  <div className="muted small">{r.what}</div>
                </div>
                <div className="kpi-report">See the business case report</div>
                <div className="muted small">A company-wide figure: Connected Care cannot measure it here.</div>
              </div>
            ))}
          </section>
        ))}
      </div>
      <p className="muted small" style={{ marginTop: 16 }}>
        Large figure: the whole evaluation period. Trend: the same KPI over the 30 days up to each day (plan cost: 4 weeks), with few breakdowns and visits per window, so single events move it.
        Warning time comes from the prediction back-test; plan cost from {data.kpis.find((k) => k.key === "plan_cost")?.weeks} replayed weeks.
      </p>
    </>
  );
}
