import { useCallback, useEffect, useState, type ReactNode } from "react";

/** Load data once (and on reload()); keeps the previous data while refetching. */
export function useData<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, deps);
  const reload = useCallback(() => {
    setLoading(true);
    run()
      .then((d) => {
        setData(d);
        setError(null);
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, [run]);
  useEffect(reload, [reload]);
  return { data, error, loading, reload };
}

export function Loading({ error }: { error?: string | null }) {
  return error ? <p className="error">Could not load: {error}</p> : <p className="muted">Loading…</p>;
}

type StatusKind = "good" | "warning" | "serious" | "critical";

/** Status from the 30-day failure probability: the same rule as the "at risk" KPI. */
export function healthStatus(p30: number | null, machineStatus?: string): { kind: StatusKind; label: string } {
  if (machineStatus === "down") return { kind: "critical", label: "Down" };
  if (p30 == null) return { kind: "warning", label: "No data" };
  if (p30 >= 0.5) return { kind: "serious", label: "At risk" };
  if (p30 >= 0.2) return { kind: "warning", label: "Watch" };
  return { kind: "good", label: "Healthy" };
}

export function Status({ kind, children }: { kind: StatusKind; children: ReactNode }) {
  return <span className={`status ${kind}`}>{children}</span>;
}

export function HealthStatus({ health, p30, status }: { health: number | null; p30: number | null; status?: string }) {
  const s = healthStatus(p30, status);
  return (
    <Status kind={s.kind}>
      {s.label}
      {health != null && status !== "down" ? <span className="muted"> · {Math.round(health)}</span> : null}
    </Status>
  );
}

export function StatTile({ label, value, delta, good, hero }: { label: string; value: ReactNode; delta?: ReactNode; good?: boolean; hero?: boolean }) {
  return (
    <div className={`card tile${hero ? " hero" : ""}`}>
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {delta ? <div className={`delta${good ? " good" : ""}`}>{delta}</div> : null}
    </div>
  );
}

export function Contract({ contract }: { contract: string }) {
  const aaas = contract === "air_as_a_service";
  return <span className={`tag${aaas ? " aaas" : ""}`}>{aaas ? "Air-as-a-Service" : "Connected Care"}</span>;
}

export function Tier({ tier }: { tier: string }) {
  return <span className="tag">{tier}</span>;
}
