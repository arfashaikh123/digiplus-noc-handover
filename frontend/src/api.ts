export type Answers = {
  A1: number;
  A2: number;
  A3: number;
  A4: number | null;
  A5: string;
  A6: number | null;
  A7: number | null;
};

export type RunMetrics = {
  run_id: string;
  status: string;
  workers: number;
  batch_size?: number;
  raw_rows: number;
  clean_readings: number;
  duplicates_removed: number;
  duplicate_groups?: number;
  late_rows: number;
  malformed_rows?: number;
  parse_seconds: number;
  ingest_seconds: number;
  analytics_seconds: number;
  duration_seconds: number;
  rows_per_second: number;
  peak_memory_mb: number;
  finished_at?: string;
  first_reading_policy?: string;
};

export type Summary = {
  cards: {
    total_traffic_gb: number;
    clean_readings: number;
    unplanned_incidents: number;
    planned_incidents: number;
    mean_prb: number;
    sleeping_suspects: number;
    active_cells: number;
    decommissioned_cells: number;
    total_cells: number;
    sites: number;
    missing_readings: number;
    raw_rows: number;
    duplicates_removed: number;
  };
  traffic: { total_gb: number; day1_gb: number; day2_gb: number; counter_resets: number };
  readings: Record<string, number>;
  incidents: { total: number; planned: number; unplanned: number };
  sleeping: { high_confidence: number; investigation: number; a5: string; cells: string[] };
  prb: { mean: number; valid_readings: number; missing_readings: number; invalid_readings: number };
  pipeline: RunMetrics;
  answers: Answers;
  change_request: { status: string; post_a2: number | null; post_a3: number | null };
  generated_at: string;
  categories: string[];
};

export type CellRow = {
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  band_mhz: number;
  status: string;
  decommissioned_at: string | null;
  readings: number;
  expected_readings: number;
  missing_readings: number;
  traffic_bytes: number;
  traffic_gb: number;
  day1_gb: number;
  day2_gb: number;
  counter_resets: number;
  down_intervals: number;
  mean_prb: number | null;
  sleeping_suspect: boolean;
  sleeping_confidence: number | null;
  decommissioned: boolean;
};

export type TimelinePoint = {
  interval_index: number;
  ts: string;
  traffic_bytes: number;
  traffic_gb: number;
  avg_prb: number | null;
  prb_count: number;
  available_cells: number;
  down_cells: number;
  missing_readings: number;
  decommissioned_cells: number;
  planned_incidents: number;
  unplanned_incidents: number;
};

export type Incident = {
  incident_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  affected_cell_ids: string[];
  start_utc: string;
  end_utc: string;
  duration_minutes: number;
  classification: "planned" | "unplanned";
  maintenance_ticket: string | null;
  maintenance_activity: string | null;
  explanation: string;
  cell_interval_count: number;
};

export type SleepingCandidate = {
  candidate_id: string;
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  baseline_bytes: number;
  actual_bytes: number;
  baseline_avg_bytes: number;
  actual_avg_bytes: number;
  reduction_pct: number;
  availability_pct: number;
  anomaly_start_utc: string;
  anomaly_end_utc: string;
  duration_minutes: number;
  busy_intervals: number;
  matched_intervals: number;
  confidence_score: number;
  confidence_label: "high" | "investigation";
  included_in_a5: boolean;
  explanation: string;
};

export type SeriesPoint = {
  interval_index: number;
  ts: string;
  traffic_bytes: number | null;
  traffic_gb: number | null;
  avail_sec: number | null;
  prb_norm: number | null;
  present: boolean;
  status: string;
  status_code: number;
  status_explanation: string;
};

export type Quality = {
  readiness: Record<string, number>;
  missing_readings_by_cell: {
    cell_id: string;
    site_id: string;
    vendor: string;
    missing: number;
    expected: number;
    readings: number;
  }[];
  duplicate_groups_by_cell: { cell_id: string; duplicate_groups: number; extra_rows: number }[];
  interval_totals: Record<string, number>;
  explanations: Record<string, string>;
  cells: { total: number; active: number; decommissioned: number; sites: number; clusters: number; vendors: number };
};

export type NetworkMap = {
  interval_index: number;
  ts: string;
  counts: { available: number; down: number; unknown: number; decommissioned: number };
  clusters: {
    cluster: string;
    cells: number;
    sites: { site_id: string; cells: { cell_id: string; site_id: string; vendor: string; band_mhz: number; status: string; status_code: number; status_explanation: string; traffic_gb: number | null; prb_norm: number | null }[] }[];
  }[];
  legend: { status: string; colour: string; meaning: string }[];
};

export type Benchmark = {
  runs: Record<string, RunMetrics & { wall_clock_seconds: number; measured_at: string }>;
  comparison: {
    one_worker_seconds: number;
    four_worker_seconds: number;
    speedup_1_to_4: number | null;
    rows_per_second_1: number;
    rows_per_second_4: number;
    honest_note: string;
  };
};

export type Handover = {
  answers: Answers;
  change_request_status: string;
  baseline: Answers;
  post_change: { A6: number | null; A7: number | null; request_id: string | null };
  diagnostics: Record<string, unknown>;
  generated_at: string;
};

export type ChangeRequestState = {
  status: string;
  request_id?: string | null;
  description?: string | null;
  post_a2?: number | null;
  post_a3?: number | null;
  baseline_a2?: number | null;
  baseline_a3?: number | null;
  min_consecutive_down_intervals?: number;
  request?: {
    status?: string;
    request_id?: string | null;
    description?: string | null;
    operations?: unknown[];
  } | null;
  comparison?: {
    traffic_delta_gb?: number;
    incident_delta?: number;
    reclassified_to_planned?: number;
    late_rows?: {
      rows_in_file: number;
      parsed: number;
      applied: number;
      filled_gaps: number;
      replaced_readings: number;
      ignored_lower_ingest_seq: number;
      older_than_2h_watermark: number;
      watermark: string | null;
    };
  } | null;
};

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, init);
  const text = await response.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : {};
  } catch {
    throw new Error(`${path}: non-JSON response (${response.status})`);
  }
  const payload = body as { handover_ref?: string; status?: string; message?: string; data?: T };
  if (!response.ok || payload.status === "error") {
    throw new Error(payload.message || `${path} failed with ${response.status}`);
  }
  if (payload.data === undefined) {
    return payload as T;
  }
  return payload.data;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  summary: () => request<Summary>("/api/summary"),
  answers: () => request<Handover>("/api/answers"),
  quality: () => request<Quality>("/api/quality"),
  cells: (query: string) => request<{ total: number; count: number; items: CellRow[] }>(`/api/cells?${query}`),
  cell: (id: string) =>
    request<{ cell: CellRow; totals: CellRow; incidents: Incident[]; sleeping_candidate: SleepingCandidate | null }>(`/api/cells/${id}`),
  cellSeries: (id: string, query = "day=2") => request<{ cell_id: string; total_traffic_gb: number; range: { start_index: number; end_index: number; points: number }; points: SeriesPoint[] }>(`/api/cells/${id}/timeseries?${query}`),
  timeline: (query = "day=2") => request<{ range: { start_index: number; end_index: number; points: number }; items: TimelinePoint[] }>(`/api/timeline?${query}`),
  networkMap: (index: number) => request<NetworkMap>(`/api/network-map?interval_index=${index}`),
  incidents: (query = "") => request<{ summary: { total: number; planned: number; unplanned: number }; total: number; items: Incident[] }>(`/api/incidents?${query}`),
  sleeping: () => request<{ a5: string; high_confidence_count: number; investigation_count: number; high_confidence: SleepingCandidate[]; investigation: SleepingCandidate[]; thresholds: Record<string, number> }>("/api/sleeping-cells"),
  traffic: (query: string) => request<{ group_by: string; total_gb: number; series: { name: string; value_gb: number; cells?: number }[] }>(`/api/traffic?${query}`),
  prb: (query: string) => request<{ overall_mean_prb: number | null; total_valid_readings: number; series: { name: string; mean_prb: number | null; count: number }[] }>(`/api/prb?${query}`),
  vendors: () => request<{ items: { name: string; cells: number; traffic_gb: number; mean_prb: number | null; unplanned_incidents: number; sleeping_suspects: number }[] }>("/api/vendors"),
  clusters: () => request<{ items: { name: string; cells: number; traffic_gb: number; mean_prb: number | null; unplanned_incidents: number; sleeping_suspects: number }[] }>("/api/clusters"),
  maintenance: () => request<{ items: { ticket: string; site_id: string; activity: string; start_ist: string; end_ist: string; start_utc: string; end_utc: string; incident_count: number; planned_incident_count: number; unplanned_overlap_count: number }[] }>("/api/maintenance"),
  pipelineStatus: () => request<{ pipeline: { state: string; progress: number; message: string; error?: string }; data_loaded: boolean }>("/api/pipeline/status"),
  pipelineRuns: () => request<{ current: RunMetrics | null; history: RunMetrics[]; pipeline: { state: string; progress: number; message: string }; benchmark: Benchmark | null }>("/api/pipeline/runs"),
  runPipeline: (workers: number) =>
    request<{ accepted: boolean }>("/api/pipeline/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ workers }),
    }),
  upload: (files: { kpi?: File; cells?: File; maintenance?: File }, workers: number) => {
    const form = new FormData();
    if (files.kpi) form.append("kpi", files.kpi);
    if (files.cells) form.append("cells", files.cells);
    if (files.maintenance) form.append("maintenance", files.maintenance);
    form.append("workers", String(workers));
    return request<{ accepted: boolean; upload_directory: string }>("/api/pipeline/upload", { method: "POST", body: form });
  },
  changeRequest: () => request<{ configured: Record<string, unknown>; state: ChangeRequestState; latest_result: Record<string, unknown> | null; note: string }>("/api/change-request"),
  applyChangeRequest: (payload: unknown) =>
    request<ChangeRequestState>("/api/change-request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
};
