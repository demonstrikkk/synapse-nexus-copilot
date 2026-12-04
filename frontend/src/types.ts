export type Tone = 'neutral' | 'good' | 'warn' | 'bad' | 'info' | 'accent';

export interface Operator {
  username: string;
  display_name: string;
  role: string;
}

export interface HealthSystem {
  status: string;
  detail?: string;
  base_url?: string;
  latency_ms?: number;
  [key: string]: unknown;
}

export interface BuildRecord {
  build_id: string;
  integration_id: string;
  cli_version: string;
  mode: string;
  provider: string;
  model: string;
  server_name: string;
  status: string;
  build_succeeded?: boolean;
  mcp_ready?: boolean;
  tool_error?: string | null;
  exit_code: number | null;
  generated_path: string | null;
  tool_count: number;
  started_at: string;
  finished_at: string;
  stdout?: string;
  stderr?: string;
  transport?: string;
  server_id?: string;
  metadata?: Record<string, unknown>;
}

export interface GeneratedTool {
  build_id: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  server_path: string;
}

export interface StatusResponse {
  mode: string;
  dolibarr: HealthSystem;
  gitea: HealthSystem;
  synapse: HealthSystem;
  llm: HealthSystem & { provider?: string; model?: string };
  missing_live_requirements: string[];
  missing_write_requirements: string[];
  config: Record<string, unknown>;
  counts: {
    investigations: number;
    pending_approvals: number;
    executions: number;
    verified_executions: number;
  };
  builds: BuildRecord[];
  integration_health: Record<string, unknown>[];
  supported_actions: string[];
}

export interface HealthResponse {
  mode: string;
  dolibarr: Pick<HealthSystem, 'status'>;
  gitea: Pick<HealthSystem, 'status'>;
  synapse: Pick<HealthSystem, 'status'> & {
    mcp?: { hosted_ready?: boolean; transport_mode?: string };
  };
  llm: Pick<HealthSystem, 'status'> & { provider?: string; model?: string };
  council: { status: string };
  missing_live_requirements: string[];
  missing_write_requirements: string[];
}

export interface EvidenceRecord {
  evidence_id: string;
  investigation_id: string;
  integration_id: string;
  source_system: string;
  record_type: string;
  source_record_id: string;
  tool: string;
  retrieved_at: string;
  source_updated_at: string | null;
  content_hash: string;
  freshness: string;
  retrieval_status: string;
  fact_classification: string;
  provenance: string;
  observed: Record<string, unknown>;
}

export interface Finding {
  finding_id: string;
  finding_type: string;
  fact_category: string;
  severity: string;
  claim: string;
  evidence_ids: string[];
  risk_score: number;
  risk_breakdown: Record<string, unknown>;
}

export interface Correlation {
  correlation_id: string;
  left_system: string;
  left_record: string;
  right_system: string;
  right_record: string;
  method: string;
  classification?: string;
  verified: boolean;
  confidence: number;
  evidence?: string;
}

export interface Recommendation {
  recommendation_id: string;
  summary: string;
  rationale: string;
  risk: string;
  evidence_ids: string[];
}

export interface BlastRadiusRelationship {
  source_system: string;
  source_object_type: string;
  source_record_id: string;
  target_system: string;
  target_object_type: string;
  target_record_id: string;
  target_ref?: string;
  relationship_type: string;
  match_method: string;
  verification_status: string;
  evidence?: string;
}

export interface BlastRadiusOrder {
  order_id: string;
  ref: string;
  customer_id: string;
  customer_name: string | null;
  status: string;
  delivery_date: string | null;
  exposed_units: number;
  exposed_value: number;
  products: { product_id: string; ref: string | null; qty: number }[];
}

export interface BlastRadius {
  issue: string;
  issue_url: string;
  priority: string;
  products: { product_id: string; ref: string | null; label: string | null }[];
  relationships: BlastRadiusRelationship[];
  affected_orders: BlastRadiusOrder[];
  affected_customers: { customer_id: string; name: string }[];
  exposed_units: number;
  exposed_value: number;
  formula: string;
  score: number;
  risk_breakdown?: Record<string, unknown>;
}

export interface ProposedAction {
  action_id: string;
  action_type: string;
  target_system: string;
  target_record: string;
  parameters: Record<string, unknown>;
  rationale: string;
  requires_approval: boolean;
}

export interface InvestigationStep {
  step: number;
  capability: string;
  arguments: Record<string, unknown>;
  status: string;
  latency_ms: number;
  evidence_id?: string;
  error?: string;
}

export interface Investigation {
  investigation_id: string;
  query: string;
  actor: string;
  intent: string;
  intent_detail?: Record<string, unknown>;
  capability_registry_version?: number;
  read_mode?: string;
  status: string;
  confidence: number;
  confidence_meaning: string;
  evidence_coverage?: number;
  verified_relationships?: { verified: number; total: number };
  freshness?: { current: number; unknown: number; unknown_sources: string[] };
  unresolved_questions?: number;
  answer_reliability?: { status: string; note: string };
  headline: string;
  answer: string;
  narrative_source: string;
  resolution: Record<string, unknown> | null;
  clarification: Record<string, unknown> | null;
  findings: Finding[];
  correlations: Correlation[];
  blast_radius?: BlastRadius | null;
  recommendations: Recommendation[];
  proposed_actions: ProposedAction[];
  evidence: EvidenceRecord[];
  steps: InvestigationStep[];
  limitations: string[];
  summary_facts: Record<string, unknown>;
  tool_calls: number;
  elapsed_ms: number;
  created_at: string;
  model: { enabled: boolean; provider: string; model: string };
}

export interface InvestigationSummary {
  investigation_id: string;
  query: string;
  intent: string;
  headline: string;
  status: string;
  confidence: number;
  created_at: string;
  findings: number;
  evidence: number;
  proposed_actions: number;
}

export interface PlannedAction {
  action_id?: string;
  action_type: string;
  target_system: string;
  target_record: string;
  parameters: Record<string, unknown>;
  rationale: string;
}

export interface Approval {
  approval_id: string;
  execution_id: string;
  investigation_id: string;
  workflow_name: string;
  requested_by: string;
  approved_by: string | null;
  approver_role: string | null;
  summary: string;
  planned_actions: PlannedAction[];
  action_hash: string;
  approval_signature: string;
  data_version: string;
  idempotency_key: string;
  status: string;
  expires_at: string;
  created_at: string;
  decided_at: string | null;
  pre_state: Record<string, unknown>;
  expected_after: Record<string, unknown>;
  required_roles: string[];
}

export interface VerificationCheck {
  check: string;
  passed: boolean;
  expected?: unknown;
  actual?: unknown;
}

export interface Execution {
  execution_id: string;
  investigation_id: string;
  approval_id: string;
  action_type: string;
  status: string;
  steps: { step: string; status: string; detail?: unknown }[];
  verification: { verified?: boolean; checks?: VerificationCheck[]; error?: string };
  created_at: string;
  updated_at: string;
}

export interface ActionReceipt {
  receipt_id?: string;
  execution_id?: string;
  action_type?: string;
  target_system?: string;
  target_record?: string;
  [key: string]: unknown;
}

export interface ApprovalDecision {
  approval: Approval;
  execution: Execution | null;
  duplicate: boolean;
}

export interface Integration {
  integration_id: string;
  display_name: string;
  adapter_url: string;
  project_dir: string;
  read_configured: boolean;
  write_configured: boolean;
  health: HealthSystem;
  latest_build: BuildRecord | null;
  mcp?: { available: boolean; transport: string | null; server_id: string | null; server: string | null };
  tools: GeneratedTool[];
}

export interface IntegrationsResponse {
  integrations: Integration[];
  synapse: {
    available: boolean;
    executable: string;
    diagnostics: Record<string, unknown>;
    mcp?: {
      transport_mode?: string;
      hosted_ready?: boolean;
      servers?: Record<string, { transport: string | null; server_id: string | null; server: string | null }>;
    } | null;
    quota?: {
      mcp_servers_used?: number;
      mcp_servers_limit?: number;
      lines_indexed?: string;
      lines_limit?: string;
    } | null;
  };
  builds: BuildRecord[];
}

export interface CapabilityDescriptor {
  id: string;
  system: string;
  title: string;
  description: string;
  input_schema: Record<string, unknown>;
  read_only: boolean;
  provenance: string;
  record_type: string;
}

export interface CapabilityRegistryResponse {
  status: string;
  missing?: string[];
  investigation_mode: string;
  registry_version?: number;
  mcp_backed?: string[];
  direct_backed?: string[];
  capabilities: CapabilityDescriptor[];
}

export interface CapabilityRegistryRow {
  registry_version: number;
  integration_id: string;
  capability_id: string;
  tool_name: string;
  system: string;
  description: string;
  provenance: string;
  build_id: string | null;
  enabled: boolean;
  review_status: string;
  reviewed_by: string | null;
  reviewed_at: string | null;
}

export interface CapabilityRegistryList {
  active_version: number;
  version: number;
  versions: { registry_version: number; adopted_at: string }[];
  capabilities: CapabilityRegistryRow[];
}

export interface ExceptionItem {
  exception_id: string;
  source: string;
  kind: string;
  severity: string;
  record: string;
  detail: string;
  updated_at: string | null;
}

export interface CustomerSearchResult {
  customers: Record<string, unknown>[];
  count: number;
}

export interface Customer360 {
  customer: Record<string, unknown>;
  orders: Record<string, unknown>[];
  issues: Record<string, unknown>[];
  resolution: Record<string, unknown>;
  provenance: Record<string, string>;
}

export interface Observability {
  model_invocations: Record<string, unknown>[];
  failed_steps: Record<string, unknown>[];
  events: { event_id: string; investigation_id: string; sequence: number; type: string; timestamp: string; payload: Record<string, unknown> }[];
  audit: Record<string, unknown>[];
}

export interface BenchmarkResponse {
  capability: string;
  arguments: Record<string, unknown>;
  direct_http: Record<string, unknown>;
  synapse_mcp: Record<string, unknown>;
}

export interface StreamEvent {
  type: string;
  sequence?: number;
  timestamp?: string;
  [key: string]: unknown;
}

// ── Council (opt-in LangGraph pipeline) ─────────────────────────────────────
export interface CouncilVariant {
  id: string;
  name: string;
  topology: string;
  summary: string;
  specialists: string[];
  debate_rounds: number;
  critic: boolean;
  use_memory: boolean;
  use_rag: boolean;
  use_tool_forge: boolean;
  max_tool_calls: number;
  expected_llm_calls: [number, number];
  cost: string;
  best_for: string;
}

export interface CouncilAgent {
  name: string;
  role: string;
  description: string;
  skills: string[];
  protocol: string;
}

export interface CouncilClaim {
  key: string;
  text: string;
  category: string;
  evidence_ids: string[];
  polarity: string;
}

export interface CouncilOpinion {
  specialist: string;
  stance: string;
  summary: string;
  claims: CouncilClaim[];
  missing_evidence: string[];
  confidence: number;
}

export interface CouncilConflict {
  key: string;
  supporters: string[];
  refuters: string[];
  claims: string[];
}

export interface CouncilConsensus {
  decision: string;
  agreement: number;
  confidence: number;
  conflicts: CouncilConflict[];
  dissent: string[];
  rationale: string;
  rounds: number;
  threshold: number;
}

export interface CouncilMessage {
  message_id: string;
  sender: string;
  recipient: string;
  performative: string;
  round: number;
  content: Record<string, unknown>;
  created_at: string;
}

export interface CouncilResult {
  run_id: string;
  query: string;
  actor: string;
  variant: string;
  intent: string;
  status: string;
  headline: string;
  answer: string;
  consensus: CouncilConsensus;
  opinions: CouncilOpinion[];
  critiques: { from_specialist: string; target_specialist: string; verdict: string; objections: string[] }[];
  evidence: Record<string, unknown>[];
  findings: Record<string, unknown>[];
  limitations: string[];
  forged_tools: Record<string, unknown>[];
  memory_hits: { query?: string; headline?: string; score?: number; method?: string }[];
  usage: { calls?: number; prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
  tool_calls: number;
  elapsed_ms: number;
  narrative_source: string;
}

export interface CouncilStatus {
  enabled: boolean;
  default_variant: string;
  tool_forge: boolean;
  variants: CouncilVariant[];
  agents: CouncilAgent[];
  forge_catalogue: {
    capability: string;
    name: string;
    system: string;
    title: string;
    path: string;
    params: { name: string; type: string; required: boolean; description: string }[];
  }[];
  forged_tools: { tool_id: string; name: string; status: string; validation: Record<string, unknown> }[];
  recent_runs: { run_id: string; query: string; variant: string; decision: string; status: string; agreement: number; confidence: number; total_tokens: number; elapsed_ms: number; created_at: string }[];
  model: Record<string, unknown>;
}

export interface ChangeNode {
  system: string;
  object_type: string;
  record_id: string;
}

export interface ChangeImpact {
  changed: ChangeNode;
  affected_nodes: ChangeNode[];
  edges: {
    relationship_id: string;
    source: string;
    target: string;
    type: string;
    verification_status: string;
  }[];
  affected_investigations: string[];
  verified_edges: number;
  pending_edges: number;
  formula: string;
}

export interface SourceChangeEvent {
  event_id: string;
  source_system: string;
  source_object_type: string;
  source_record_id: string;
  change_type: string;
  occurred_at: string;
  received_at: string;
  sequence: number;
  delivery_id?: string | null;
  status: string;
  payload: Record<string, unknown>;
  impact: ChangeImpact | Record<string, never>;
  refreshed_at?: string | null;
}

export interface RelationshipRow {
  relationship_id: string;
  source_system: string;
  source_object_type: string;
  source_record_id: string;
  target_system: string;
  target_object_type: string;
  target_record_id: string;
  relationship_type: string;
  match_method: string;
  verification_status: string;
  evidence: string;
  investigation_id?: string | null;
  last_verified_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface RelationshipResponse {
  summary: { total: number; verified: number; pending: number; rejected: number };
  relationships: RelationshipRow[];
}
