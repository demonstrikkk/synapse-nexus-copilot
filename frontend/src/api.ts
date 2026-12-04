import type {
  Approval,
  ApprovalDecision,
  BenchmarkResponse,
  CapabilityRegistryList,
  CapabilityRegistryResponse,
  CapabilityRegistryRow,
  CouncilMessage,
  CouncilResult,
  CouncilStatus,
  Customer360,
  CustomerSearchResult,
  ExceptionItem,
  Execution,
  IntegrationsResponse,
  Investigation,
  InvestigationSummary,
  HealthResponse,
  Observability,
  Operator,
  RelationshipResponse,
  SourceChangeEvent,
  ChangeImpact,
  StatusResponse,
  StreamEvent,
} from './types';

const TOKEN_KEY = 'nexus.operator.token';
let authToken: string | null = sessionStorage.getItem(TOKEN_KEY);

export function setAuthToken(token: string | null) {
  authToken = token;
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

export function getAuthToken(): string | null {
  return authToken;
}

function describeError(data: unknown, response: Response): string {
  if (data && typeof data === 'object') {
    const record = data as Record<string, unknown>;
    const detail = record.detail ?? record.error ?? record.message;
    if (typeof detail === 'string') return detail;
    if (detail && typeof detail === 'object') {
      const nested = detail as Record<string, unknown>;
      const missing = Array.isArray(nested.missing) ? (nested.missing as string[]) : [];
      if (missing.length) return `${String(nested.message ?? 'Blocked')} — ${missing.join('; ')}`;
      return JSON.stringify(detail);
    }
  }
  return `${response.status} ${response.statusText}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (authToken) headers.Authorization = `Bearer ${authToken}`;
  const response = await fetch(path, { ...init, headers });
  const text = await response.text();
  const data = text ? (JSON.parse(text) as unknown) : null;
  if (!response.ok) throw new Error(describeError(data, response));
  return data as T;
}

function get<T>(path: string): Promise<T> {
  return request<T>(path);
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
}

export const api = {
  login: (username: string, password: string) =>
    post<{ access_token: string; user: Operator }>('/api/auth/login', { username, password }),
  streamToken: () =>
    post<{ stream_token: string; expires_in: number }>('/api/auth/stream-token'),

  status: () => get<StatusResponse>('/api/nexus/status'),
  health: () => get<HealthResponse>('/api/nexus/health'),
  capabilities: () => get<CapabilityRegistryResponse>('/api/nexus/capabilities'),
  capabilityRegistry: (version?: number) =>
    get<CapabilityRegistryList>(`/api/nexus/capabilities/registry${version ? `?version=${version}` : ''}`),
  reviewCapability: (capabilityId: string, enabled: boolean, version?: number) =>
    post<{ capability: CapabilityRegistryRow; registry_version: number }>(
      `/api/nexus/capabilities/${encodeURIComponent(capabilityId)}/review`,
      { enabled, version }
    ),
  exceptions: () => get<{ exceptions: ExceptionItem[]; count: number; notes: string[] }>('/api/nexus/exceptions'),

  listInvestigations: () => get<{ investigations: InvestigationSummary[] }>('/api/nexus/investigations'),
  getInvestigation: (id: string) =>
    get<{ investigation: Investigation; events: StreamEvent[]; steps: unknown[]; evidence: unknown[] }>(
      `/api/nexus/investigations/${encodeURIComponent(id)}`
    ),

  listApprovals: () => get<{ approvals: Approval[] }>('/api/nexus/approvals'),
  proposeApproval: (investigationId: string, actionId: string) =>
    post<Approval>('/api/nexus/approvals', { investigation_id: investigationId, action_id: actionId }),
  decideApproval: (approvalId: string, approve: boolean) =>
    post<ApprovalDecision>(`/api/nexus/approvals/${encodeURIComponent(approvalId)}/decide`, { approve }),

  listExecutions: () => get<{ executions: Execution[]; receipts: Record<string, unknown>[] }>('/api/nexus/executions'),

  integrations: () => get<IntegrationsResponse>('/api/nexus/integrations'),
  testIntegration: (id: string) => post<Record<string, unknown>>(`/api/nexus/integrations/${id}/test`),
  refreshMcp: (id: string) =>
    post<{ integration_id: string; server_path: string; tools: Record<string, unknown>[]; count: number }>(
      `/api/nexus/integrations/${id}/mcp/refresh`
    ),
  callMcpTool: (id: string, tool: string, args: Record<string, unknown>) =>
    post<{ tool: string; result: { isError: boolean; content: unknown[] }; latency_ms: number }>(
      `/api/nexus/integrations/${id}/mcp/call`,
      { tool, arguments: args }
    ),
  discover: (id: string, body: Record<string, unknown>) =>
    post<Record<string, unknown>>(`/api/nexus/integrations/${id}/discover`, body),

  searchCustomers: (q: string) =>
    get<CustomerSearchResult>(`/api/nexus/customers/search?q=${encodeURIComponent(q)}&limit=10`),
  customer360: (id: string) => get<Customer360>(`/api/nexus/customers/${encodeURIComponent(id)}/360`),

  observability: () => get<Observability>('/api/nexus/observability'),

  relationships: (verificationStatus?: string) =>
    get<RelationshipResponse>(
      `/api/nexus/relationships${verificationStatus ? `?verification_status=${encodeURIComponent(verificationStatus)}` : ''}`
    ),

  listChanges: (sourceSystem?: string) =>
    get<{ events: SourceChangeEvent[]; ordering: string }>(
      `/api/nexus/changes${sourceSystem ? `?source_system=${encodeURIComponent(sourceSystem)}` : ''}`
    ),
  getChange: (eventId: string) =>
    get<{ event: SourceChangeEvent; impact: ChangeImpact }>(
      `/api/nexus/changes/${encodeURIComponent(eventId)}`
    ),
  refreshChange: (eventId: string) =>
    post<{ event: SourceChangeEvent; impact: ChangeImpact }>(
      `/api/nexus/changes/${encodeURIComponent(eventId)}/refresh`
    ),
  benchmark: (capability: string, args: Record<string, unknown>) =>
    post<BenchmarkResponse>('/api/nexus/benchmark', { capability, arguments: args }),

  councilStatus: () => get<CouncilStatus>('/api/council/status'),
  councilRun: (query: string, variant?: string) =>
    post<CouncilResult>('/api/council/runs', { query, variant }),
  councilRunDetail: (runId: string) => get<CouncilResult>(`/api/council/runs/${encodeURIComponent(runId)}`),
  councilMessages: (runId: string) =>
    get<{ run_id: string; messages: CouncilMessage[] }>(
      `/api/council/runs/${encodeURIComponent(runId)}/messages`
    ),
  councilForge: (capability: string, sample_arguments: Record<string, unknown>) =>
    post<{ spec: Record<string, unknown>; status: string; validation: Record<string, unknown>; path: string | null }>(
      '/api/council/forge',
      { capability, sample_arguments }
    ),
  councilApproveForge: (name: string) =>
    post<{ name: string; status: string; approved_by: string }>(
      `/api/council/forge/${encodeURIComponent(name)}/approve`
    ),

  async streamInvestigation(
    query: string,
    handlers: {
      onEvent: (event: StreamEvent) => void;
      onResult: (result: Investigation) => void;
      onError: (message: string) => void;
    }
  ): Promise<() => void> {
    let streamToken: string;
    try {
      const minted = await post<{ stream_token: string; expires_in: number }>('/api/auth/stream-token');
      streamToken = minted.stream_token;
    } catch (error) {
      handlers.onError(error instanceof Error ? error.message : String(error));
      return () => undefined;
    }
    const source = new EventSource(
      `/api/nexus/investigations/stream?query=${encodeURIComponent(query)}&stream_token=${encodeURIComponent(streamToken)}`
    );
    source.onmessage = (message) => {
      try {
        const parsed = JSON.parse(message.data) as StreamEvent;
        if (parsed.type === 'result') {
          handlers.onResult((parsed as unknown as { payload: Investigation }).payload);
          source.close();
          return;
        }
        if (parsed.type === 'error') {
          handlers.onError(String((parsed as unknown as { error: string }).error));
          source.close();
          return;
        }
        handlers.onEvent(parsed);
      } catch (error) {
        handlers.onError(String(error));
        source.close();
      }
    };
    source.onerror = () => {
      handlers.onError('Event stream closed before the investigation finished.');
      source.close();
    };
    return () => source.close();
  },
};
