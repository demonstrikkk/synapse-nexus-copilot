export interface CircuitBreakerStat {
  server: string;
  state: 'CLOSED' | 'OPEN' | 'HALF_OPEN';
  total_calls: number;
  errors: number;
  consecutive_failures: number;
  last_latency_ms: number;
  avg_latency_ms: number;
  last_error: string | null;
}

export interface HealthResponse {
  orchestrator: string;
  orders_erp: { service?: string; status: string; orders_count?: number };
  support_desk: { service?: string; status: string; open_tickets?: number };
  circuits: CircuitBreakerStat[];
}

export interface WireTraceEvent {
  id: string;
  timestamp: string;
  server: string;
  method: string;
  tool: string;
  arguments: Record<string, unknown>;
  response: unknown;
  latency_ms: number;
  status: 'OK' | 'CONFIRMATION_REQUIRED' | 'ERROR';
  bytes: number;
}

export interface EvidenceRecord {
  evidence_id: string;
  investigation_id: string;
  source_system: string;
  source_endpoint: string;
  source_record_id: string;
  retrieved_at: string;
  freshness: 'CURRENT' | 'STALE' | 'UNAVAILABLE';
  content_hash: string;
  observed: unknown;
}

export interface FindingRecord {
  finding_id: string;
  finding_type: string;
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
  claim: string;
  risk_score: number;
  risk_breakdown: Record<string, number>;
}

export interface ApprovalRecord {
  approval_id: string;
  execution_id: string;
  investigation_id?: string;
  workflow_name: string;
  requested_by: string;
  approved_by?: string | null;
  approver_role?: string | null;
  summary: string;
  planned_actions: unknown;
  action_hash: string;
  data_version: string;
  idempotency_key: string;
  status: string;
  expires_at: string;
  created_at?: string;
}

export interface CopilotResult {
  investigation_id: string;
  intent: string;
  headline: string;
  answer: string;
  data: Record<string, any>;
  findings: FindingRecord[];
  evidence: EvidenceRecord[];
  limitations: string[];
  pending_approval: ApprovalRecord | null;
  trace: WireTraceEvent[];
  total_latency_ms: number | string;
}

export interface ExceptionItem {
  exception_id: string;
  type: string;
  severity: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW';
  entity: string;
  summary: string;
  recommended_query: string;
}

export interface SimulationResult {
  shipment_id: string;
  extra_delay_days: number;
  current_eta_days_late: number;
  simulated_eta_days_late: number;
  current_total_exposure: number;
  simulated_total_exposure: number;
  exposure_delta: number;
  orders: Array<{
    order_id: string;
    customer_name: string;
    tier: string;
    current_risk: number;
    simulated_risk: number;
    risk_delta: number;
    current_exposure: number;
    simulated_exposure: number;
    exposure_delta: number;
    newly_breached_sla: boolean;
  }>;
  mutated_database: boolean;
}

export interface BenchmarkResponse {
  shipment_id: string;
  sample_size: number;
  composed_workflow: {
    tool_calls: number;
    median_ms: number;
    p95_ms: number;
    payload_bytes: number;
    has_approval_gate: boolean;
  };
  granular_tools: {
    tool_calls: number;
    median_ms: number;
    p95_ms: number;
    payload_bytes: number;
    has_approval_gate: boolean;
  };
  deterministic_baseline: {
    http_calls: number;
    median_ms: number;
    p95_ms: number;
    payload_bytes: number;
  };
  speedup_vs_granular: number;
  call_reduction_pct: number;
}
