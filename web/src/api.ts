// Typed client for the FastAPI backend (see backend/src/apm/api/app.py).

export type Kpis = {
  jobs_total: number;
  jobs_scheduled: number;
  code_red_total: number;
  code_red_scheduled: number;
  in_idle_window: number | null;
  production_stop_h: number;
  travel_km: number;
  service_cost: number;
  production_loss: number;
  waiting_risk_cost: number;
  unscheduled_risk_cost: number;
  total_cost: number;
  priority_served: number;
};

export type Summary = {
  now: string;
  machines: { total: number; down: number; at_risk: number; healthy: number };
  health_bands: Record<string, number>;
  avg_health: number;
  jobs: { scheduled: number; unscheduled: number; confirmed: number; code_red: number };
  contract_value_at_risk_eur: number;
  plan: null | { created_at: string; plan_start: string; optimized: Kpis; naive: Kpis };
  inbox: { notification_drafts: number; purchase_orders: number };
};

export type MachineRow = {
  machine_id: number;
  serial: string;
  model: string;
  customer: string;
  customer_id: number;
  contract_tier: string;
  city: string;
  lat: number;
  lon: number;
  criticality: number;
  status: string;
  usage_pattern: string;
  health: number | null;
  p_fail_7d: number | null;
  p_fail_30d: number | null;
  likely_failure: string | null;
  rul_days: number | null;
  explanation: string | null;
};

export type Job = {
  job_id: number;
  machine_id: number;
  customer: string;
  contract_tier: string;
  site: string;
  type: string;
  status: string;
  failure_mode: string;
  priority_eur: number;
  code_red: boolean;
  duration_h: number;
  predicted_failure: string | null;
  scheduled_start: string | null;
  scheduled_end: string | null;
  technician: string | null;
  needs_customer_approval: boolean;
  parts: { sku: string; qty: number; available: boolean }[];
  reason: string;
};

export type MachineDetail = {
  machine_id: number;
  serial: string;
  model: string;
  status: string;
  criticality: number;
  running_hours: number;
  installed: string;
  usage_pattern: string;
  site: { city: string; name: string };
  customer: {
    name: string;
    industry: string;
    contract_tier: string;
    annual_contract_value_eur: number;
    sla_response_hours: number;
    downtime_cost_eur_per_h: number;
  };
  assessment: null | {
    health: number;
    p_fail_7d: number;
    p_fail_30d: number;
    likely_failure: string | null;
    rul_days: number | null;
    explanation: string | null;
    model: string;
  };
  upcoming_blackouts: { start: string; end: string; reason: string }[];
  jobs: Job[];
};

export type Telemetry = {
  machine_id: number;
  ts: string[];
  running: number[];
  signals: Record<string, (number | null)[]>;
  labels: Record<string, string>;
};

export type Customer = {
  customer_id: number;
  name: string;
  industry: string;
  contract_tier: string;
  annual_contract_value_eur: number;
  sla_response_hours: number;
  downtime_cost_eur_per_h: number;
  machines: number;
  machines_down: number;
  machines_at_risk: number;
  avg_health: number | null;
  open_jobs: number;
  sites: { city: string; lat: number; lon: number }[];
};

export type Visit = {
  job_id: number;
  machine_id: number;
  customer: string;
  city: string;
  start: string;
  end: string;
  type: string;
  status: string;
  failure_mode: string;
  code_red: boolean;
  needs_customer_approval: boolean;
};

export type Schedule = {
  plan_start: string;
  days: number;
  technicians: {
    technician_id: number;
    name: string;
    home_base: string;
    skills: string[];
    visits: Visit[];
    absences: { start: string; end: string; reason: string }[];
  }[];
};

export type Inbox = {
  notifications: ({
    notification_id: number;
    customer: string;
    job_id: number;
    channel: string;
    machine: string;
    affected_part: string;
    urgency: string;
    predicted_duration_h: number;
    slot: string;
    technician: string | null;
    needs_blackout_exception: boolean;
    message: string;
  })[];
  purchase_orders: {
    purchase_order_id: number;
    sku: string;
    name: string;
    quantity: number;
    value_eur: number;
    supplier: string;
    reason: string | null;
    expected_delivery: string | null;
  }[];
  blackout_exceptions: { job_id: number; machine_id: number; start: string | null; reason: string }[];
};

export type AgentRun = {
  run_id: number;
  kind: string;
  model: string;
  started_at: string;
  stop_reason: string | null;
  turns: number;
  input_tokens: number;
  output_tokens: number;
  final_text: string | null;
  actions?: { seq: number; tool: string; input: Record<string, unknown>; output: string; is_error: boolean }[];
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  summary: () => request<Summary>("/api/summary"),
  machines: () => request<MachineRow[]>("/api/machines"),
  machine: (id: number) => request<MachineDetail>(`/api/machines/${id}`),
  telemetry: (id: number, days = 21) => request<Telemetry>(`/api/machines/${id}/telemetry?days=${days}`),
  customers: () => request<Customer[]>("/api/customers"),
  jobs: () => request<Job[]>("/api/jobs"),
  schedule: () => request<Schedule>("/api/schedule"),
  inbox: () => request<Inbox>("/api/inbox"),
  replan: () => request<{ jobs: number; scheduled: number }>("/api/plan", { method: "POST" }),
  decideNotification: (id: number, action: "approve" | "reject") =>
    request(`/api/notifications/${id}/${action}`, { method: "POST" }),
  decideOrder: (id: number, action: "approve" | "reject") =>
    request(`/api/purchase-orders/${id}/${action}`, { method: "POST" }),
  agentRuns: () => request<AgentRun[]>("/api/agent/runs"),
  agentRun: (id: number) => request<AgentRun>(`/api/agent/runs/${id}`),
  runAgent: (kind: "weekly-plan" | "event" | "ask", text?: string) =>
    request<AgentRun>(`/api/agent/${kind}`, {
      method: "POST",
      body: text === undefined ? undefined : JSON.stringify({ text }),
    }),
};

// ---------------------------------------------------------------- formatting

export const eur = (v: number) =>
  new Intl.NumberFormat("en-GB", { style: "currency", currency: "EUR", notation: v >= 100_000 ? "compact" : "standard", maximumFractionDigits: v >= 100_000 ? 1 : 0 }).format(v);

export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)} %`);

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";
