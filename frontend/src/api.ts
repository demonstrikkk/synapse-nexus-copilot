import type {
  ApprovalRecord,
  BenchmarkResponse,
  CircuitBreakerStat,
  CopilotResult,
  ExceptionItem,
  HealthResponse,
  SimulationResult,
  WireTraceEvent,
} from './types';

let authToken: string | null = null;

export function setAuthToken(token: string | null) {
  authToken = token;
}

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((init?.headers as Record<string, string>) || {}),
  };
  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }
  const res = await fetch(url, { ...init, headers });
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error(data?.error || data?.detail || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export const api = {
  login: (username: string, password: string) =>
    fetchJson<{ access_token: string; user: { username: string; display_name: string; role: string } }>(
      '/api/auth/login',
      { method: 'POST', body: JSON.stringify({ username, password }) }
    ),
  getHealth: () => fetchJson<HealthResponse>('/api/health'),
  getCircuits: () => fetchJson<{ circuits: CircuitBreakerStat[] }>('/api/mcp/circuits'),
  getExceptions: () => fetchJson<{ exceptions: ExceptionItem[]; count: number }>('/api/exceptions'),
  getInvestigations: () => fetchJson<{ investigations: any[] }>('/api/investigations'),
  getApprovals: () => fetchJson<{ approvals: ApprovalRecord[] }>('/api/approvals'),
  decideApproval: (approval_id: string, approve: boolean) =>
    fetchJson<Record<string, any>>(`/api/approvals/${approval_id}/decide`, {
      method: 'POST',
      body: JSON.stringify({ approve }),
    }),
  getExecutions: () => fetchJson<{ executions: any[]; events: any[] }>('/api/executions'),
  getSnapshot: () => fetchJson<Record<string, any>>('/api/systems/snapshot'),
  simulateDelay: (shipment_id: string, extra_delay_days: number) =>
    fetchJson<SimulationResult>('/api/simulations/delay', {
      method: 'POST',
      body: JSON.stringify({ shipment_id, extra_delay_days }),
    }),
  getIntegrations: () => fetchJson<Record<string, any>>('/api/integrations'),
  discoverRoutes: () => fetchJson<Record<string, any>>('/api/integrations/discover', { method: 'POST' }),
  approveRoute: (routeId: string) =>
    fetchJson<Record<string, any>>(`/api/integrations/routes/${encodeURIComponent(routeId)}/approve`, {
      method: 'POST',
    }),
  runBenchmark: (shipment_id = 'SHP-9042') =>
    fetchJson<BenchmarkResponse>('/api/benchmark/compare', {
      method: 'POST',
      body: JSON.stringify({ shipment_id }),
    }),
  getConfigExport: () => fetchJson<Record<string, any>>('/api/config/export'),
  runMultiAgent: () => fetchJson<Record<string, any>>('/api/multi-agent/coordinate', { method: 'POST' }),
  getAutomationStatus: () => fetchJson<{ automation: Record<string, any> }>('/api/automation/status'),
  runAutomationSweep: () => fetchJson<Record<string, any>>('/api/automation/sweep', { method: 'POST' }),

  streamCopilotQuery(
    query: string,
    callbacks: {
      onStatus: (msg: string) => void;
      onTrace: (ev: WireTraceEvent) => void;
      onResult: (res: CopilotResult) => void;
      onError: (err: string) => void;
    }
  ): () => void {
    const url = authToken
      ? `/api/agent/stream?query=${encodeURIComponent(query)}&token=${encodeURIComponent(authToken)}`
      : `/api/agent/stream?query=${encodeURIComponent(query)}`;
    const es = new EventSource(url);
    es.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data);
        if (parsed.type === 'intent.classified') callbacks.onStatus(`Intent: ${parsed.intent}`);
        else if (parsed.type === 'tool.started') callbacks.onStatus(`Calling ${parsed.server}:${parsed.tool}...`);
        else if (parsed.type === 'tool.completed' && parsed.event) callbacks.onTrace(parsed.event);
        else if (parsed.type === 'evidence.recorded') callbacks.onStatus(`Recorded ${parsed.count} evidence items`);
        else if (parsed.type === 'finding.computed') callbacks.onStatus(`Computed ${parsed.findings_count} findings`);
        else if (parsed.type === 'result') {
          callbacks.onResult(parsed.payload);
          es.close();
        } else if (parsed.type === 'error') {
          callbacks.onError(parsed.error);
          es.close();
        }
      } catch (e) {
        callbacks.onError(String(e));
        es.close();
      }
    };
    es.onerror = () => {
      callbacks.onError('SSE stream interrupted');
      es.close();
    };
    return () => es.close();
  },
};
