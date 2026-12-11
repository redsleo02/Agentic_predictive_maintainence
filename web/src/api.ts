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
  contract_value_at_risk_chf: number;
  contracts: { machines: number; annual_value_chf: number; fee_chf: number };
  customer_value: {
    fee_chf: number;
    saving_chf: number;
    downtime_h_without: number;
    downtime_h_with: number;
    lost_production_without_chf: number;
    lost_production_with_chf: number;
    return_on_fee: number | null;
  };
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
  annual_fee_chf: number;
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
  priority_chf: number;
  code_red: boolean;
  duration_h: number;
  predicted_failure: string | null;
  scheduled_start: string | null;
  scheduled_end: string | null;
  technician: string | null;
  needs_customer_approval: boolean;
  parts: { sku: string; qty: number; available: boolean }[];
  reason: string;
  agent_factor: number | null;
  agent_reason: string | null;
};

export type Diagnosis = {
  failure_mode: string;
  agrees_with_model: boolean;
  confidence: "low" | "medium" | "high";
  summary: string;
  evidence: string[];
  recommended_action: string;
  customer_summary: string;
  created_at: string;
  run_id: number | null;
  is_current: boolean;
};

export type MachineDetail = {
  machine_id: number;
  serial: string;
  model: string;
  status: string;
  annual_fee_chf: number;
  criticality: number;
  running_hours: number;
  installed: string;
  usage_pattern: string;
  site: { city: string; name: string };
  customer: {
    name: string;
    industry: string;
    contract_tier: string;
    annual_contract_value_chf: number;
    sla_response_hours: number;
    downtime_cost_chf_per_h: number;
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
  agent_diagnosis: Diagnosis | null;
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
  annual_contract_value_chf: number;
  sla_response_hours: number;
  downtime_cost_chf_per_h: number;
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
    value_chf: number;
    supplier: string;
    reason: string | null;
    expected_delivery: string | null;
  }[];
  blackout_exceptions: { job_id: number; machine_id: number; start: string | null; reason: string }[];
  requests: DispatcherRequest[];
};

export type DispatcherRequest = {
  request_id: number;
  created_at: string;
  source: string;
  customer: string;
  machine_id: number | null;
  text: string;
  preferred_dates: string | null;
  status: "open" | "handed_to_agent";
  run_id: number | null;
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
  role: string;
  trigger: string;
  parent_id: number | null;
  running: boolean;
  task: string;
  tool_count: number;
  actions?: { seq: number; tool: string; input: Record<string, unknown>; output: string; is_error: boolean }[];
};

export type Kpi = {
  key: "availability" | "breakdowns" | "lost_production" | "service_cost" | "warning_time" | "false_alarms" | "plan_cost";
  group: "customer" | "aerocomp" | "agent";
  better: "up" | "down";
  value: number;
  today: number | null;
  trend: (number | null)[];
  dates: string[];
  counts?: [number, number];
  share_3d?: number;
  weeks?: number;
};

export type KpiBoard = { as_of: string; machines: number; weeks: number; kpis: Kpi[] };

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
  kpis: () => request<KpiBoard>("/api/kpis"),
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
  agentRuns: () => request<AgentRun[]>("/api/agent/runs?limit=60"),
  agentRun: (id: number) => request<AgentRun>(`/api/agent/runs/${id}`),
  agentStatus: () => request<{ triggers_enabled: boolean; queued: number; running: number[]; last_error: string | null }>("/api/agent/status"),
  diagnose: (machineId: number) => request<{ queued: boolean }>(`/api/machines/${machineId}/diagnose`, { method: "POST" }),
  decideRequest: (id: number, action: "agent" | "done") => request(`/api/requests/${id}/${action}`, { method: "POST" }),
  // weekly-plan / event are queued (returns {queued: true}); ask answers directly with the run.
  runAgent: (kind: "weekly-plan" | "event" | "ask", text?: string) =>
    request<AgentRun & { queued?: boolean }>(`/api/agent/${kind}`, {
      method: "POST",
      body: text === undefined ? undefined : JSON.stringify({ text }),
    }),
};

// ---------------------------------------------------------------- formatting

export const chf = (v: number) =>
  new Intl.NumberFormat("en-GB", { style: "currency", currency: "CHF", notation: v >= 100_000 ? "compact" : "standard", maximumFractionDigits: v >= 100_000 ? 1 : 0 }).format(v);

export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)} %`);

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";

/** "2026-12-28" -> "28 Dec 2026". */
export const dayText = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "–";

/** "Mon 2026-12-07 08:22 - 10:22" -> "Mon 7 Dec, 08:22–10:22". */
export const slotText = (slot: string | null | undefined) =>
  (slot ?? "–")
    .replace(/(\d{4}-\d{2}-\d{2}) /, (_, d: string) => `${new Date(d).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}, `)
    .replace(/(\d{2}:\d{2}) - (\d{2}:\d{2})/, "$1–$2");

// ---------------------------------------------------------------- customer portal

export type CustomerOverview = {
  customer: { customer_id: number; name: string; industry: string; contract_tier: string; sla_response_hours: number };
  now: string;
  kpis: {
    machines: number;
    availability_30d: number | null;
    unplanned_downtime_h_30d: number | null;
    planned_visits: number;
    requests_awaiting_answer: number;
    machines_needing_attention: number;
  };
  machines: {
    machine_id: number;
    model: string;
    serial: string;
    site: string;
    usage_pattern: string;
    annual_fee_chf: number;
    health: number | null;
    state: string;
    state_kind: "good" | "warning" | "serious" | "critical";
    issue: string | null;
    agent_note: string | null;
    availability_30d: number | null;
    next_visit: null | { job_id: number; start: string; end: string; status: string };
  }[];
  value: CustomerValue;
};

export type CustomerValue = {
  fee_per_machine_chf: number;
  fee_chf: number;
  downtime_cost_chf_per_h: number;
  breakdowns_without: number;
  breakdowns_with: number;
  downtime_h_without: number;
  downtime_h_with: number;
  availability_without: number;
  availability_with: number;
  lost_production_without_chf: number;
  lost_production_with_chf: number;
  saving_chf: number;
  net_saving_chf: number;
  return_on_fee: number | null;
  per_machine: { machine_id: number; model: string; saving_chf: number; downtime_h_avoided: number }[];
  caught_early: {
    job_id: number;
    machine_id: number;
    model: string;
    fault: string;
    found_on: string;
    status: string;
    downtime_h_avoided: number;
    lost_production_avoided_chf: number;
  }[];
};

export type CustomerCalendar = {
  start: string;
  days: number;
  machines: { machine_id: number; name: string; site: string; pattern: string; operating: [number, number][] }[];
  blackouts: Blackout[];
  visits: { job_id: number; machine_id: number; start: string; end: string; status: string; work: string }[];
};

export type Blackout = { blackout_id: number; start: string; end: string; reason: string; machine_id: number | null; site: string | null };

export type CustomerNotification = {
  notification_id: number;
  status: string;
  job_id: number | null;
  sent_at: string | null;
  responded_at: string | null;
  machine: string;
  affected_part: string;
  parts: string[];
  urgency: string;
  predicted_duration_h: number;
  slot: string;
  technician: string | null;
  needs_blackout_exception: boolean;
  message: string;
};

export const customerApi = {
  directory: () => request<{ customer_id: number; name: string; industry: string }[]>("/api/customer"),
  overview: (cid: number) => request<CustomerOverview>(`/api/customer/${cid}`),
  calendar: (cid: number, days = 14) => request<CustomerCalendar>(`/api/customer/${cid}/calendar?days=${days}`),
  notifications: (cid: number) => request<CustomerNotification[]>(`/api/customer/${cid}/notifications`),
  accept: (cid: number, nid: number) => request(`/api/customer/${cid}/notifications/${nid}/accept`, { method: "POST" }),
  reschedule: (cid: number, nid: number, body: { reason: string; unavailable_from?: string; unavailable_to?: string }) =>
    request<{ status: string; new_slot: string | null; message: string; agent_triggered?: boolean }>(`/api/customer/${cid}/notifications/${nid}/reschedule`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  addBlackout: (cid: number, body: { start_date: string; end_date: string; reason: string; machine_id: number | null }) =>
    request(`/api/customer/${cid}/blackouts`, { method: "POST", body: JSON.stringify(body) }),
  deleteBlackout: (cid: number, bid: number) => request(`/api/customer/${cid}/blackouts/${bid}`, { method: "DELETE" }),
  chat: (cid: number, messages: ChatMessage[]) =>
    request<{ reply: string; run_id: number }>(`/api/customer/${cid}/chat`, { method: "POST", body: JSON.stringify({ messages }) }),
  setUsage: (cid: number, mid: number, pattern: string) =>
    request(`/api/customer/${cid}/machines/${mid}/usage`, { method: "PUT", body: JSON.stringify({ pattern }) }),
};

export type ChatMessage = { role: "user" | "assistant"; text: string };

export const completeJob = (id: number) => request(`/api/jobs/${id}/complete`, { method: "POST" });

export const PATTERN_LABELS: Record<string, string> = {
  one_shift: "1 shift, Mon–Fri 06–14",
  two_shift: "2 shifts, Mon–Fri 06–22",
  two_shift_sat: "2 shifts + Saturday morning",
  three_shift: "3 shifts, Mon–Fri around the clock",
  continuous: "24/7",
};

// ---------------------------------------------------------------- spare parts

export type PartRow = {
  part_id: number;
  sku: string;
  name: string;
  category: string;
  unit: string;
  unit_cost_chf: number;
  supplier: string;
  lead_time_days: number;
  stock_value_chf: number;
  forecast: { committed: number[]; predicted: number[]; baseline: number[] };
  jobs_waiting: number;
  stock: number;
  on_order: number;
  safety_stock: number;
  reorder_point: number;
  order_up_to: number;
  inventory_position: number;
  order_qty: number;
  order_by: string | null;
  stockout_week: number | null;
  projected: number[];
  urgent: boolean;
};

export type PartsData = {
  kpis: { stock_value_chf: number; parts_below_reorder_point: number; parts_at_risk_of_stockout: number; jobs_waiting_for_parts: number; on_order_value_chf: number };
  weeks: string[];
  parts: PartRow[];
};

export type PurchaseOrderRow = {
  purchase_order_id: number;
  sku: string;
  name: string;
  quantity: number;
  value_chf: number;
  status: string;
  created_by: string;
  auto_approved: boolean;
  sap_reference: string | null;
  reason: string | null;
  created_at: string;
  expected_delivery: string | null;
  delivered_at: string | null;
};

export const partsApi = {
  parts: () => request<PartsData>("/api/parts"),
  plan: () => request<{ created: PurchaseOrderRow[] }>("/api/parts/plan", { method: "POST" }),
  orders: () => request<PurchaseOrderRow[]>("/api/purchase-orders"),
  sync: (advanceDays = 0) =>
    request<{ today: string; pushed: unknown[]; received: unknown[]; stock_updates: number }>(`/api/sap/sync?advance_days=${advanceDays}`, { method: "POST" }),
  status: () => request<{ system: string; last_sync: null | { at: string; today: string; pushed: unknown[]; received: unknown[]; stock_updates: number } }>("/api/sap/status"),
};

export const CONTRACT_LABELS: Record<string, string> = {
  connected_care: "Connected Care",
  air_as_a_service: "Air-as-a-Service",
};
