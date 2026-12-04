import { chf, customerApi, type CustomerValue } from "../../api";
import { Loading, StatTile, useData } from "../../components/common";

const day = (iso: string) => new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
const STATUS: Record<string, string> = {
  proposed: "being planned",
  scheduled: "visit proposed",
  confirmed: "visit confirmed",
  in_progress: "technician on site",
  done: "fixed",
};

/** Horizontal comparison bars: what downtime costs per year without and with Connected Care. */
function CostComparison({ v }: { v: CustomerValue }) {
  const rows = [
    { name: "Without Connected Care", sub: "lost production", value: v.lost_production_without_chf, color: "var(--axis)" },
    { name: "With Connected Care", sub: "lost production", value: v.lost_production_with_chf, color: "var(--series-1)" },
    { name: "Extra cost of Connected Care", sub: `${chf(v.fee_per_machine_chf - v.basic_fee_per_machine_chf)} per machine over a basic contract`, value: v.extra_fee_chf, color: "var(--series-2)" },
  ];
  const max = Math.max(...rows.map((r) => r.value)) || 1;
  return (
    <div className="cmp" role="table" aria-label="Cost per year without and with Connected Care">
      {rows.map((r) => {
        const w = (r.value / max) * 78;
        return (
          <div key={r.name} style={{ display: "contents" }} role="row">
            <div role="rowheader">{r.name}<div className="muted small">{r.sub}</div></div>
            <div className="bar-track" role="cell">
              <div className="bar" style={{ width: `${w}%`, background: r.color }} title={`${r.name}: ${chf(r.value)} per year`} />
              <span className="bar-value" style={{ left: `${w}%` }}>{chf(r.value)}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function CustomerSavings({ cid }: { cid: number }) {
  const { data, error } = useData(() => customerApi.overview(cid), [cid]);
  if (!data) return <Loading error={error} />;
  const v = data.value;
  const avoidedH = v.downtime_h_without - v.downtime_h_with;
  const caughtValue = v.caught_early.reduce((a, c) => a + c.lost_production_avoided_chf, 0);
  return (
    <>
      <h1>My savings</h1>
      <p className="subtitle">What Connected Care is worth to {data.customer.name}: more uptime, less lost production</p>

      <div className="card savings-hero banner-good">
        <div>
          <div className="muted">Expected saving per year</div>
          <div className="big">{chf(v.saving_chf)}</div>
          <div style={{ marginTop: 6 }}>
            in avoided lost production for {data.kpis.machines} machines,{" "}
            <strong>{v.return_on_extra_fee?.toFixed(1)}× the extra cost over a basic service contract</strong>
          </div>
          <div className="muted small" style={{ marginTop: 4 }}>
            Connected Care {chf(v.fee_per_machine_chf)} instead of a basic contract at {chf(v.basic_fee_per_machine_chf)} per machine and year.
            Net saving after the extra cost: {chf(v.net_saving_chf)} per year
          </div>
        </div>
        <CostComparison v={v} />
      </div>

      <div className="kpis">
        <StatTile label="Downtime avoided per year" value={`${avoidedH.toLocaleString("en-GB")} h`} delta={`${v.downtime_h_without} h → ${v.downtime_h_with} h of operating time`} good />
        <StatTile label="Availability" value={`${(v.availability_with * 100).toFixed(2)} %`} delta={`instead of ${(v.availability_without * 100).toFixed(2)} % without monitoring`} good />
        <StatTile label="Breakdowns per year" value={`${v.breakdowns_with}`} delta={`instead of ${v.breakdowns_without}: faults are fixed before they stop production`} good />
        <StatTile label="Cost of one hour of downtime" value={chf(v.downtime_cost_chf_per_h)} delta="your production loss per hour, as agreed in the contract" />
      </div>

      <div className="grid cols-2">
        <div className="card table-wrap">
          <h2>Faults caught early</h2>
          {v.caught_early.length === 0 ? (
            <p className="muted">No developing faults right now: all machines are running normally. When the analysis finds one, it appears here with the downtime it saves you.</p>
          ) : (
            <>
              <p className="muted small" style={{ marginTop: 0 }}>
                Each of these would have become a breakdown. Fixed during a planned visit instead, they save you about{" "}
                <strong>{chf(caughtValue)}</strong> in lost production.
              </p>
              <table>
                <thead><tr><th>Machine</th><th>Fault found</th><th>Found on</th><th>Status</th><th className="num">Downtime avoided</th><th className="num">Saving</th></tr></thead>
                <tbody>
                  {v.caught_early.map((c) => (
                    <tr key={c.job_id}>
                      <td>#{c.machine_id} {c.model}</td>
                      <td>{c.fault}</td>
                      <td>{day(c.found_on)}</td>
                      <td>{STATUS[c.status] ?? c.status}</td>
                      <td className="num">{c.downtime_h_avoided} h</td>
                      <td className="num">{chf(c.lost_production_avoided_chf)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
        <div className="card table-wrap">
          <h2>Saving per machine and year</h2>
          <table>
            <thead><tr><th>Machine</th><th className="num">Downtime avoided</th><th className="num">Saving</th><th className="num">Extra cost</th></tr></thead>
            <tbody>
              {[...v.per_machine].sort((a, b) => b.saving_chf - a.saving_chf).map((m) => (
                <tr key={m.machine_id}>
                  <td>#{m.machine_id} {m.model}</td>
                  <td className="num">{m.downtime_h_avoided} h</td>
                  <td className="num">{chf(m.saving_chf)}</td>
                  <td className="num muted">{chf(v.fee_per_machine_chf - v.basic_fee_per_machine_chf)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <p className="muted small" style={{ marginTop: 16 }}>
        How we estimate: without predictive maintenance a compressor breaks down about {(v.breakdowns_without / data.kpis.machines).toFixed(1)} times a year,
        with Connected Care about {(v.breakdowns_with / data.kpis.machines).toFixed(1)} times (AeroComp fleet data). A breakdown stops the machine for the
        response time of your contract plus the repair, during your operating hours; a backup compressor reduces the loss. Planned visits are put into
        your idle times wherever possible.
      </p>
    </>
  );
}
