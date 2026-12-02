import { useMemo, useRef, useState, type ReactNode } from "react";

// Hand-built SVG charts following the reference marks: hairline grid, 2px lines,
// <= 24px bars with a rounded data end, one hue per single-series chart,
// a crosshair tooltip on lines and per-bar tooltips on bars.

type Tip = { x: number; y: number; content: ReactNode } | null;

function Tooltip({ tip }: { tip: Tip }) {
  if (!tip) return null;
  return (
    <div className="tooltip" style={{ left: tip.x + 14, top: tip.y + 14 }}>
      {tip.content}
    </div>
  );
}

function niceTicks(min: number, max: number, count = 4): number[] {
  if (!isFinite(min) || !isFinite(max)) return [];
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 0.001; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}

const fmtTick = (v: number) => (Math.abs(v) >= 10_000 ? `${Math.round(v / 1000)}K` : v.toLocaleString("en-GB", { maximumFractionDigits: 2 }));

/** Bar path with a 4px rounded data end (right) and a square baseline end (left). */
function hbar(x: number, y: number, w: number, h: number, r = 4) {
  if (w <= 0) return "";
  const rr = Math.min(r, w, h / 2);
  return `M${x},${y} H${x + w - rr} Q${x + w},${y} ${x + w},${y + rr} V${y + h - rr} Q${x + w},${y + h} ${x + w - rr},${y + h} H${x} Z`;
}

/** Ranked horizontal bars, one hue, value at the bar tip. */
export function RankedBars({ items, format, label }: { items: { name: string; value: number }[]; format: (v: number) => string; label: string }) {
  const [tip, setTip] = useState<Tip>(null);
  const sorted = [...items].sort((a, b) => b.value - a.value);
  const max = Math.max(...sorted.map((d) => d.value), 1);
  const nameW = 190;
  const valueW = 70;
  const width = 520;
  const row = 28;
  const barH = 16;
  const plotW = width - nameW - valueW;
  return (
    <>
      <svg className="chart" viewBox={`0 0 ${width} ${sorted.length * row}`} role="img" aria-label={label}>
        {sorted.map((d, i) => {
          const w = (d.value / max) * plotW;
          const y = i * row + (row - barH) / 2;
          return (
            <g key={d.name}>
              <text x={0} y={y + barH / 2 + 4} style={{ fill: "var(--text-primary)" }}>
                {d.name.length > 30 ? `${d.name.slice(0, 29)}…` : d.name}
              </text>
              <path
                className="bar"
                d={hbar(nameW, y, Math.max(w, 1), barH)}
                tabIndex={0}
                onPointerMove={(e) => setTip({ x: e.clientX, y: e.clientY, content: <><strong>{format(d.value)}</strong><br />{d.name}</> })}
                onPointerLeave={() => setTip(null)}
                onFocus={(e) => {
                  const r = (e.target as SVGElement).getBoundingClientRect();
                  setTip({ x: r.right, y: r.top, content: <><strong>{format(d.value)}</strong><br />{d.name}</> });
                }}
                onBlur={() => setTip(null)}
              />
              <text x={nameW + w + 6} y={y + barH / 2 + 4}>{format(d.value)}</text>
            </g>
          );
        })}
        <line className="baseline" x1={nameW} x2={nameW} y1={0} y2={sorted.length * row} />
      </svg>
      <Tooltip tip={tip} />
    </>
  );
}

/** One series over time (small-multiple panel) with a crosshair tooltip. Nulls break the line. */
export function LineChart({ ts, values, title, unit }: { ts: string[]; values: (number | null)[]; title: string; unit?: string }) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [tip, setTip] = useState<Tip>(null);
  const width = 360;
  const height = 150;
  const m = { l: 40, r: 10, t: 8, b: 22 };
  const pw = width - m.l - m.r;
  const ph = height - m.t - m.b;
  const { ticks, lo, hi, path } = useMemo(() => {
    const vals = values.filter((v): v is number => v != null);
    const lo0 = Math.min(...vals);
    const hi0 = Math.max(...vals);
    const t = niceTicks(lo0, hi0);
    const lo = t[0] ?? lo0;
    const hi = t[t.length - 1] ?? hi0;
    let d = "";
    let pen = false;
    values.forEach((v, i) => {
      if (v == null) {
        pen = false;
        return;
      }
      const x = m.l + (i / Math.max(values.length - 1, 1)) * pw;
      const y = m.t + ph - ((v - lo) / (hi - lo || 1)) * ph;
      d += `${pen ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
      pen = true;
    });
    return { ticks: t, lo, hi, path: d };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values]);
  const xOf = (i: number) => m.l + (i / Math.max(values.length - 1, 1)) * pw;
  const yOf = (v: number) => m.t + ph - ((v - lo) / (hi - lo || 1)) * ph;
  const days = ts.map((t, i) => [t, i] as const).filter(([t]) => t.endsWith("T00:00:00"));
  const labelEvery = Math.ceil(days.length / 4) || 1;

  const onMove = (e: React.PointerEvent) => {
    const box = ref.current!.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width) * width;
    const i = Math.round(((x - m.l) / pw) * (values.length - 1));
    if (i < 0 || i >= values.length) return;
    setHover(i);
    const v = values[i];
    setTip({
      x: e.clientX,
      y: e.clientY,
      content: (
        <>
          <strong>{v == null ? "stopped" : `${v.toLocaleString("en-GB", { maximumFractionDigits: 2 })}${unit ? ` ${unit}` : ""}`}</strong>
          <br />
          {new Date(ts[i]).toLocaleString("en-GB", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}
        </>
      ),
    });
  };

  return (
    <figure className="card" style={{ margin: 0 }}>
      <div className="small" style={{ fontWeight: 600, marginBottom: 6 }}>{title}</div>
      <svg ref={ref} className="chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title}
           onPointerMove={onMove} onPointerLeave={() => { setHover(null); setTip(null); }}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="gridline" x1={m.l} x2={width - m.r} y1={yOf(t)} y2={yOf(t)} />
            <text x={m.l - 6} y={yOf(t) + 4} textAnchor="end">{fmtTick(t)}</text>
          </g>
        ))}
        {days.filter((_, k) => k % labelEvery === 0).map(([t, i]) => (
          <text key={t} x={xOf(i)} y={height - 6} textAnchor="middle">
            {new Date(t).toLocaleDateString("en-GB", { day: "2-digit", month: "2-digit" })}
          </text>
        ))}
        <path className="line" d={path} />
        {hover != null && (
          <>
            <line className="crosshair" x1={xOf(hover)} x2={xOf(hover)} y1={m.t} y2={m.t + ph} />
            {values[hover] != null && <circle className="dot" cx={xOf(hover)} cy={yOf(values[hover]!)} r={4} />}
          </>
        )}
        <rect x={m.l} y={m.t} width={pw} height={ph} fill="transparent" />
      </svg>
      <Tooltip tip={tip} />
    </figure>
  );
}

/** Tall segmented bar: one whole split into <= 6 parts, share printed where it fits, legend below. */
export function SegmentedBar({ parts }: { parts: { name: string; value: number; color: string; dark?: boolean }[] }) {
  const total = parts.reduce((s, p) => s + p.value, 0) || 1;
  return (
    <div>
      <div className="segbar" role="img" aria-label={parts.map((p) => `${p.name}: ${p.value}`).join(", ")}>
        {parts.filter((p) => p.value > 0).map((p) => (
          <div key={p.name} title={`${p.name}: ${p.value}`} style={{ flex: p.value, background: p.color, color: p.dark ? "#0b0b0b" : "#fff" }}>
            {p.value / total >= 0.08 ? p.value : ""}
          </div>
        ))}
      </div>
      <div className="legend">
        {parts.map((p) => (
          <span key={p.name}><i style={{ background: p.color }} />{p.name} ({p.value})</span>
        ))}
      </div>
    </div>
  );
}
