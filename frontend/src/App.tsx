import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, setAuthToken } from './api';
import { InvestigationWorkspace } from './components/InvestigationWorkspace';
import { LandingHomeView } from './components/LandingHomeView';
import {
  ApprovalsCenterView,
  Customers360View,
  ExceptionCenterView,
  ExecutionsView,
  OverviewView,
} from './components/OperationsViews';
import { BenchmarkView, IntegrationsView, ObservabilityView } from './components/PlatformViews';
import type {
  ApprovalRecord,
  BenchmarkResponse,
  CircuitBreakerStat,
  CopilotResult,
  ExceptionItem,
  HealthResponse,
  WireTraceEvent,
} from './types';

type NavId =
  | 'home'
  | 'overview'
  | 'exceptions'
  | 'investigations'
  | 'customers'
  | 'approvals'
  | 'executions'
  | 'integrations'
  | 'benchmark'
  | 'observability';

export function App() {
  const [nav, setNav] = useState<NavId>('home');
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [circuits, setCircuits] = useState<CircuitBreakerStat[]>([]);
  const [exceptions, setExceptions] = useState<ExceptionItem[]>([]);
  const [investigations, setInvestigations] = useState<any[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRecord[]>([]);
  const [executions, setExecutions] = useState<{ executions: any[]; events: any[] }>({ executions: [], events: [] });
  const [snapshot, setSnapshot] = useState<Record<string, any> | null>(null);
  const [integrationsData, setIntegrationsData] = useState<Record<string, any> | null>(null);
  const [benchmark, setBenchmark] = useState<BenchmarkResponse | null>(null);
  const [benchRunning, setBenchRunning] = useState(false);
  const [mcpConfig, setMcpConfig] = useState<Record<string, any> | null>(null);
  const [authUser, setAuthUser] = useState<{ username: string; display_name: string; role: string } | null>(null);
  const [multiAgentRes, setMultiAgentRes] = useState<Record<string, any> | null>(null);
  const [automationState, setAutomationState] = useState<Record<string, any> | null>(null);

  const [query, setQuery] = useState(
    'Which customers are affected by delayed shipments, and have they raised a support ticket?'
  );
  const [running, setRunning] = useState(false);
  const [streamStatus, setStreamStatus] = useState<string | null>(null);
  const [liveTraces, setLiveTraces] = useState<WireTraceEvent[]>([]);
  const [result, setResult] = useState<CopilotResult | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const closeStreamRef = useRef<(() => void) | null>(null);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 2600);
  };

  const refreshCore = useCallback(async () => {
    try {
      const [h, exc, apr, inv, autoRes] = await Promise.all([
        api.getHealth(),
        api.getExceptions(),
        api.getApprovals(),
        api.getInvestigations(),
        api.getAutomationStatus(),
      ]);
      setHealth(h);
      setCircuits(h.circuits || []);
      setExceptions(exc.exceptions || []);
      setApprovals(apr.approvals || []);
      setInvestigations(inv.investigations || []);
      setAutomationState(autoRes.automation || null);
      setErrorBanner(null);
    } catch (err: any) {
      setErrorBanner(err.message);
    }
  }, []);

  const runStreamQuery = useCallback((qText: string) => {
    if (closeStreamRef.current) closeStreamRef.current();
    setNav('investigations');
    setRunning(true);
    setStreamStatus('Resolving cross-system evidence...');
    setLiveTraces([]);
    setErrorBanner(null);

    closeStreamRef.current = api.streamCopilotQuery(qText, {
      onStatus: (msg) => setStreamStatus(msg),
      onTrace: (ev) => setLiveTraces((prev) => [...prev, ev]),
      onResult: (res) => {
        setResult(res);
        setRunning(false);
        setStreamStatus(null);
        refreshCore();
      },
      onError: (err) => {
        setErrorBanner(err);
        setRunning(false);
        setStreamStatus(null);
      },
    });
  }, [refreshCore]);

  const signInAs = async (username: string, password: string) => {
    try {
      const res = await api.login(username, password);
      setAuthToken(res.access_token);
      setAuthUser(res.user);
      setErrorBanner(null);
      notify(`Signed in: ${res.user.username} (${res.user.role})`);
    } catch (err: any) {
      setErrorBanner(err.message);
    }
  };

  const handleDecideApproval = async (id: string, approve: boolean) => {
    try {
      const res = await api.decideApproval(id, approve);
      notify(`Approval ${res.status}`);
      await refreshCore();
      setExecutions(await api.getExecutions());
    } catch (err: any) {
      setErrorBanner(err.message);
    }
  };

  useEffect(() => {
    signInAs('maya.lin', 'ops-manager-2026').then(() => {
      refreshCore();
      runStreamQuery(query);
    });
    return () => {
      if (closeStreamRef.current) closeStreamRef.current();
    };
  }, []);

  useEffect(() => {
    if (nav === 'customers' && !snapshot) api.getSnapshot().then(setSnapshot).catch((e) => setErrorBanner(e.message));
    if (nav === 'executions') api.getExecutions().then(setExecutions).catch((e) => setErrorBanner(e.message));
    if (nav === 'integrations') api.getIntegrations().then(setIntegrationsData).catch((e) => setErrorBanner(e.message));
    if (nav === 'benchmark' && !benchmark) {
      setBenchRunning(true);
      api.runBenchmark('SHP-9042').then(setBenchmark).catch((e) => setErrorBanner(e.message)).finally(() => setBenchRunning(false));
    }
    if (nav === 'observability') {
      api.getCircuits().then((c) => setCircuits(c.circuits)).catch(() => {});
      if (!mcpConfig) api.getConfigExport().then(setMcpConfig).catch(() => {});
    }
  }, [nav]);

  const ordersOk = health?.orders_erp?.status === 'healthy';
  const supportOk = health?.support_desk?.status === 'healthy';
  const pendingApprovals = approvals.filter((a) => a.status === 'PENDING_APPROVAL').length;

  if (nav === 'home') {
    return (
      <LandingHomeView
        health={health}
        exceptionsCount={exceptions.length}
        pendingApprovals={pendingApprovals}
        onEnterWorkbench={() => setNav('investigations')}
        onEnterOverview={() => setNav('overview')}
      />
    );
  }

  return (
    <div className="min-h-screen flex bg-[#09090b] text-zinc-100">
      {/* Sidebar */}
      <aside className="w-56 border-r border-zinc-800 bg-[#09090b] flex flex-col shrink-0">
        <div className="h-12 px-4 border-b border-zinc-800 flex items-center gap-2">
          <div className="w-5 h-5 rounded bg-zinc-100 text-zinc-950 flex items-center justify-center font-bold text-xs font-mono">
            S
          </div>
          <span className="font-semibold text-sm tracking-tight">SYNAPSE NEXUS</span>
        </div>

        <div className="p-3 space-y-5 flex-1 overflow-y-auto">
          <div className="space-y-1">
            <div className="px-2 text-[10px] font-mono text-zinc-500 uppercase tracking-wider">Operations</div>
            {(
              [
                ['home', 'Product Home'],
                ['overview', 'Overview'],
                ['exceptions', `Exception Center (${exceptions.length})`],
                ['investigations', 'Investigations'],
                ['customers', 'Customers 360'],
                ['approvals', `Approvals (${pendingApprovals})`],
                ['executions', 'Workflow Executions'],
              ] as [NavId, string][]
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setNav(id)}
                className={`w-full text-left px-2.5 py-1.5 rounded text-xs transition-colors ${
                  nav === id ? 'bg-zinc-800 text-zinc-100 font-medium' : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="space-y-1">
            <div className="px-2 text-[10px] font-mono text-zinc-500 uppercase tracking-wider">Platform</div>
            {(
              [
                ['integrations', 'Integrations & Registry'],
                ['benchmark', 'Track 2 Benchmark'],
                ['observability', 'Observability & Config'],
              ] as [NavId, string][]
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setNav(id)}
                className={`w-full text-left px-2.5 py-1.5 rounded text-xs transition-colors ${
                  nav === id ? 'bg-zinc-800 text-zinc-100 font-medium' : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="p-3 border-t border-zinc-800 space-y-2 text-[11px] font-mono text-zinc-400">
          <div className="space-y-1">
            <div className="text-[10px] text-zinc-500 uppercase">Operator JWT</div>
            <select
              value={authUser?.username || 'maya.lin'}
              onChange={(e) => {
                const creds: Record<string, string> = {
                  'maya.lin': 'ops-manager-2026',
                  'arjun.mehta': 'finance-2026',
                  'junior.analyst': 'analyst-2026',
                };
                signInAs(e.target.value, creds[e.target.value]);
              }}
              aria-label="Operator login"
              className="w-full bg-[#0c0c0e] border border-zinc-800 rounded px-2 py-1 text-[11px] text-zinc-200"
            >
              <option value="maya.lin">maya.lin (ops_mgr)</option>
              <option value="arjun.mehta">arjun.mehta (finance)</option>
              <option value="junior.analyst">junior.analyst (analyst)</option>
            </select>
          </div>
          <div className="flex items-center justify-between">
            <span>ORDERS ERP</span>
            <span className={ordersOk ? 'text-emerald-400' : 'text-red-400'}>{ordersOk ? 'Healthy' : 'Down'}</span>
          </div>
          <div className="flex items-center justify-between">
            <span>SUPPORT DESK</span>
            <span className={supportOk ? 'text-emerald-400' : 'text-red-400'}>{supportOk ? 'Healthy' : 'Down'}</span>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {errorBanner && (
          <div className="bg-red-950/60 border-b border-red-900 px-4 py-2 text-xs font-mono text-red-300 flex items-center justify-between">
            <span>ERROR: {errorBanner}</span>
            <button type="button" onClick={() => setErrorBanner(null)} className="text-red-400 hover:text-red-200">
              dismiss
            </button>
          </div>
        )}

        {nav === 'overview' && (
          <OverviewView
            health={health}
            exceptions={exceptions}
            approvals={approvals}
            investigations={investigations}
            multiAgentRes={multiAgentRes}
            automationState={automationState}
            onRunMultiAgent={() => api.runMultiAgent().then((r) => { setMultiAgentRes(r); notify('Multi-agent coordination complete'); }).catch((e) => setErrorBanner(e.message))}
            onRunSweep={() => api.runAutomationSweep().then((r) => { setAutomationState(r.state); refreshCore(); notify('Watchdog sweep complete'); }).catch((e) => setErrorBanner(e.message))}
            onInvestigate={(q) => {
              setQuery(q);
              runStreamQuery(q);
            }}
          />
        )}

        {nav === 'exceptions' && (
          <ExceptionCenterView
            exceptions={exceptions}
            onRefresh={refreshCore}
            onInvestigate={(q) => {
              setQuery(q);
              runStreamQuery(q);
            }}
          />
        )}

        {nav === 'investigations' && (
          <InvestigationWorkspace
            query={query}
            setQuery={setQuery}
            running={running}
            streamStatus={streamStatus}
            result={result}
            onRunQuery={runStreamQuery}
            onNavigateApprovals={() => setNav('approvals')}
          />
        )}

        {nav === 'customers' && (
          <Customers360View
            snapshot={snapshot}
            onInvestigateCustomer={(q) => {
              setQuery(q);
              runStreamQuery(q);
            }}
          />
        )}

        {nav === 'approvals' && (
          <ApprovalsCenterView approvals={approvals} authUser={authUser} onDecide={handleDecideApproval} onRefresh={refreshCore} />
        )}

        {nav === 'executions' && (
          <ExecutionsView
            executions={executions.executions}
            events={executions.events}
            onRefresh={() => api.getExecutions().then(setExecutions)}
          />
        )}

        {nav === 'integrations' && (
          <IntegrationsView
            integrationsData={integrationsData}
            onDiscover={() => api.discoverRoutes().then(() => api.getIntegrations().then(setIntegrationsData))}
            onApproveRoute={(rid) => api.approveRoute(rid).then(() => api.getIntegrations().then(setIntegrationsData))}
          />
        )}

        {nav === 'benchmark' && (
          <BenchmarkView
            benchmark={benchmark}
            running={benchRunning}
            onRun={() => {
              setBenchRunning(true);
              api.runBenchmark('SHP-9042').then(setBenchmark).finally(() => setBenchRunning(false));
            }}
          />
        )}

        {nav === 'observability' && (
          <ObservabilityView
            circuits={circuits}
            traces={result?.trace || liveTraces}
            mcpConfig={mcpConfig}
            onNotify={notify}
          />
        )}
      </div>

      {toast && (
        <div className="fixed bottom-4 right-4 z-50 px-3.5 py-2 rounded bg-zinc-900 border border-zinc-700 text-xs font-mono text-zinc-100 shadow-lg">
          {toast}
        </div>
      )}
    </div>
  );
}

export default App;
