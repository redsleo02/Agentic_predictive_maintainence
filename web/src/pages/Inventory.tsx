import { useState } from "react";
import { chf, dayText, partsApi, type PartRow } from "../api";
import { StackedColumns } from "../components/charts";
import { Loading, StatTile, Status, useData } from "../components/common";

function state(p: PartRow): { kind: "critical" | "serious" | "warning" | "good"; label: string } {
  if (p.urgent) return { kind: "critical", label: "job waiting" };
  if (p.stockout_week !== null && p.stockout_week < Math.ceil(p.lead_time_days / 7)) return { kind: "serious", label: "stock-out risk" };
  if (p.order_qty > 0) return { kind: "warning", label: "order now" };
  return { kind: "good", label: "ok" };
}

export function Inventory() {
  const parts = useData(() => partsApi.parts());
  const orders = useData(() => partsApi.orders());
  const sap = useData(() => partsApi.status());
  const [selected, setSelected] = useState<number | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  const reloadAll = () => { parts.reload(); orders.reload(); sap.reload(); };
  const run = async (key: string, fn: () => Promise<string>) => {
    setBusy(key);
    try { setMsg(await fn()); reloadAll(); } catch (e) { setMsg(`Failed: ${(e as Error).message}`); } finally { setBusy(null); }
  };

  if (!parts.data) return <Loading error={parts.error} />;
  const { kpis, weeks, parts: rows } = parts.data;
  const flagged = rows.filter((p) => state(p).kind !== "good");
  const shown = showAll ? rows : flagged;
  const sel = rows.find((p) => p.part_id === selected) ?? flagged[0] ?? rows[0];
  const wk = weeks.map((w) => new Date(w).toLocaleDateString("en-GB", { day: "2-digit", month: "2-digit" }));
  const last = sap.data?.last_sync;

  return (
    <>
      <h1>Spare parts</h1>
      <p className="subtitle">Demand forecast from planned jobs, predicted failures and normal wear · reorder policy with 95 % service level · stock mastered in SAP ({sap.data?.system ?? "…"})</p>
      <div className="kpis">
        <StatTile label="Stock value" value={chf(kpis.stock_value_chf)} />
        <StatTile label="Parts below reorder point" value={kpis.parts_below_reorder_point} />
        <StatTile label="Stock-out risk (8 weeks)" value={kpis.parts_at_risk_of_stockout} delta="without new orders" />
        <StatTile label="Jobs waiting for parts" value={kpis.jobs_waiting_for_parts} />
        <StatTile label="On order" value={chf(kpis.on_order_value_chf)} />
      </div>
      <div className="row" style={{ marginBottom: 16 }}>
        <button className="primary" disabled={!!busy} onClick={() => run("plan", async () => {
          const r = await partsApi.plan();
          const auto = r.created.filter((o) => o.auto_approved).length;
          return r.created.length ? `${r.created.length} orders created: ${auto} auto-approved (< 500 CHF), ${r.created.length - auto} waiting for approval.` : "Nothing to order.";
        })}>{busy === "plan" ? "Planning…" : "Run parts planning"}</button>
        <button disabled={!!busy} onClick={() => run("sync", async () => {
          const r = await partsApi.sync(0);
          return `SAP sync: ${r.pushed.length} requisitions created, ${r.received.length} deliveries received.`;
        })}>Sync with SAP</button>
        <button disabled={!!busy} onClick={() => run("sync14", async () => {
          const r = await partsApi.sync(14);
          return `SAP sync (+14 days): ${r.pushed.length} requisitions created, ${r.received.length} deliveries received.`;
        })} title="Demo: lets deliveries due in the next 14 days arrive">Sync, 14 days later (demo)</button>
        {msg && <span className="muted">{msg}</span>}
      </div>
      {last && <p className="muted small">Last SAP sync {new Date(last.at).toLocaleString("en-GB")} (SAP date {last.today}): {last.pushed.length} requisitions, {last.received.length} deliveries, {last.stock_updates} stock updates.</p>}

      <div className="grid cols-2" style={{ marginBottom: 16 }}>
        <div className="card table-wrap">
          <div className="card-head">
            <h2>{showAll ? `All parts (${rows.length})` : `Needs action (${flagged.length})`}</h2>
            <button onClick={() => setShowAll(!showAll)}>{showAll ? "Only parts needing action" : "Show all parts"}</button>
          </div>
          <table>
            <thead><tr><th>Part</th><th>Status</th><th className="num">Stock</th><th className="num">On order</th><th className="num">ROP</th><th className="num">Need 4 wk</th><th className="num">Order</th><th>Order by</th></tr></thead>
            <tbody>
              {shown.map((p) => {
                const st = state(p);
                const need4 = [0, 1, 2, 3].reduce((s, w) => s + p.forecast.committed[w] + p.forecast.predicted[w] + p.forecast.baseline[w], 0);
                return (
                  <tr key={p.part_id} className="clickable" onClick={() => setSelected(p.part_id)} style={sel?.part_id === p.part_id ? { background: "var(--series-1-wash)" } : undefined}>
                    <td style={{ whiteSpace: "nowrap" }}>{p.sku}</td>
                    <td><Status kind={st.kind}>{st.label}</Status></td>
                    <td className="num">{p.stock}</td>
                    <td className="num">{p.on_order || "–"}</td>
                    <td className="num">{p.reorder_point.toFixed(1)}</td>
                    <td className="num">{need4.toFixed(1)}</td>
                    <td className="num">{p.order_qty || "–"}</td>
                    <td className="nowrap">{dayText(p.order_by)}</td>
                  </tr>
                );
              })}
              {shown.length === 0 && <tr><td colSpan={8} className="muted">All parts are covered.</td></tr>}
            </tbody>
          </table>
        </div>
        {sel && (
          <div className="card" style={{ position: "sticky", top: 16, alignSelf: "start" }}>
            <h2>{sel.sku}</h2>
            <p className="muted small">{sel.name} · {sel.supplier} · lead time {sel.lead_time_days} d · {chf(sel.unit_cost_chf)} per {sel.unit}</p>
            <h2 style={{ marginTop: 12 }}>Forecast demand per week</h2>
            <StackedColumns label={`Weekly demand for ${sel.sku}`} labels={wk} series={[
              { name: "planned jobs", values: sel.forecast.committed },
              { name: "predicted failures", values: sel.forecast.predicted },
              { name: "normal wear", values: sel.forecast.baseline },
            ]} />
            <h2 style={{ marginTop: 16 }}>Projected stock at week end (incl. open orders, no new orders)</h2>
            <StackedColumns label={`Projected stock for ${sel.sku}`} labels={wk}
              series={[{ name: "projected stock", values: sel.projected }]}
              refLines={[{ value: sel.reorder_point, name: "reorder point" }, { value: sel.safety_stock, name: "safety stock" }]} />
            <p className="small muted">Order-up-to level {sel.order_up_to.toFixed(1)} · inventory position {sel.inventory_position}{sel.order_qty ? ` → order ${sel.order_qty} by ${dayText(sel.order_by)}` : ""}</p>
          </div>
        )}
      </div>

      <div className="card table-wrap">
        <h2>Purchase orders</h2>
        {!orders.data ? <Loading error={orders.error} /> : orders.data.length === 0 ? <p className="muted">No orders yet. Run parts planning.</p> : (
          <table>
            <thead><tr><th>Order</th><th>Part</th><th className="num">Qty</th><th className="num">Value</th><th>Status</th><th>SAP</th><th>Created by</th><th>Delivery</th><th>Reason</th></tr></thead>
            <tbody>
              {orders.data.map((o) => (
                <tr key={o.purchase_order_id}>
                  <td>{o.purchase_order_id}</td>
                  <td className="nowrap">{o.sku}</td>
                  <td className="num">{o.quantity}</td>
                  <td className="num nowrap">{chf(o.value_chf)}</td>
                  <td><span className="cap">{o.status.replace(/_/g, " ")}</span>{o.auto_approved ? <div className="muted small">auto-approved</div> : null}</td>
                  <td>{o.sap_reference ?? "–"}</td>
                  <td className="cap">{o.created_by}</td>
                  <td>{o.delivered_at ? `delivered ${dayText(o.delivered_at)}` : dayText(o.expected_delivery)}</td>
                  <td className="small muted" style={{ maxWidth: 360 }}>{o.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="muted small">Orders below 500 CHF are approved automatically; larger ones wait in “Agent &amp; approvals”. Approved orders become purchase requisitions in SAP with the next sync.</p>
      </div>
    </>
  );
}
