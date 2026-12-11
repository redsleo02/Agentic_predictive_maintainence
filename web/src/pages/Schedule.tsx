import { useNavigate } from "react-router-dom";
import { api, type Visit } from "../api";
import { Loading, useData } from "../components/common";

const time = (iso: string) => new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

export function Schedule() {
  const nav = useNavigate();
  const { data, error } = useData(() => api.schedule());
  if (!data) return <Loading error={error} />;
  const start = new Date(data.plan_start);
  const days = Array.from({ length: data.days }, (_, d) => new Date(start.getTime() + d * 86_400_000));
  const sameDay = (a: Date, b: Date) => a.toDateString() === b.toDateString();
  const total = data.technicians.reduce((s, t) => s + t.visits.length, 0);

  return (
    <>
      <h1>Technician schedule</h1>
      <p className="subtitle">
        Week of {start.toLocaleDateString("en-GB", { day: "numeric", month: "long" })} · {total} visits ·
        hatched = absent · red edge = Code Red
      </p>
      <div className="card table-wrap">
        <div className="week-plan" style={{ ["--days" as string]: data.days }}>
          <div className="head">Technician</div>
          {days.map((d) => (
            <div key={d.toISOString()} className="head">{d.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "2-digit" })}</div>
          ))}
          {data.technicians.map((t) => (
            <Row key={t.technician_id} t={t} days={days} sameDay={sameDay} onOpen={(id) => nav(`/machines/${id}`)} />
          ))}
        </div>
      </div>
      <div className="card table-wrap" style={{ marginTop: 16 }}>
        <h2>Visits (table view)</h2>
        <table>
          <thead><tr><th>Technician</th><th>Start</th><th>End</th><th>Machine</th><th>Customer</th><th>Job</th></tr></thead>
          <tbody>
            {data.technicians.flatMap((t) => t.visits.map((v) => (
              <tr key={v.job_id}>
                <td>{t.name}</td>
                <td>{new Date(v.start).toLocaleString("en-GB", { weekday: "short", hour: "2-digit", minute: "2-digit" })}</td>
                <td>{new Date(v.end).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</td>
                <td>#{v.machine_id}</td><td>{v.customer}, {v.city}</td>
                <td>{v.failure_mode}{v.code_red ? " (Code Red)" : ""}</td>
              </tr>
            )))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Row({ t, days, sameDay, onOpen }: {
  t: { name: string; home_base: string; skills: string[]; visits: Visit[]; absences: { start: string; end: string; reason: string }[] };
  days: Date[];
  sameDay: (a: Date, b: Date) => boolean;
  onOpen: (machineId: number) => void;
}) {
  return (
    <>
      <div className="tech">
        <strong>{t.name}</strong>
        <div className="muted small">{t.home_base} · {t.skills.join(", ").replace(/_/g, " ")}</div>
      </div>
      {days.map((d) => {
        const absent = t.absences.find((a) => new Date(a.start) <= d && new Date(a.end) > d);
        return (
          <div key={d.toISOString()} className={`cell${absent ? " absent" : ""}`} title={absent ? `Absent: ${absent.reason}` : undefined}>
            {t.visits.filter((v) => sameDay(new Date(v.start), d)).map((v) => (
              <div key={v.job_id} className={`visit${v.code_red ? " red" : ""}`} onClick={() => onOpen(v.machine_id)} title={`${v.failure_mode}
${v.customer}, ${v.city}`}>
                <div className="muted">{time(v.start)}–{time(v.end)}</div>
                <strong>#{v.machine_id}</strong> {v.city}
              </div>
            ))}
          </div>
        );
      })}
    </>
  );
}
