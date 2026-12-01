import React from 'react';
import { Check, X, ShieldCheck, AlertCircle, RefreshCw } from 'lucide-react';
import type { ApprovalRecord, ExceptionItem, HealthResponse } from '../types';

export const OverviewView: React.FC<{
  health: HealthResponse | null;
  exceptions: ExceptionItem[];
  approvals: ApprovalRecord[];
  investigations: any[];
  multiAgentRes: Record<string, any> | null;
  automationState: Record<string, any> | null;
  onRunMultiAgent: () => void;
  onRunSweep: () => void;
  onInvestigate: (q: string) => void;
}> = ({ health, exceptions, approvals, investigations, multiAgentRes, automationState, onRunMultiAgent, onRunSweep, onInvestigate }) => {
  const pendingCount = approvals.filter((a) => a.status === 'PENDING_APPROVAL').length;
  const criticalExceptions = exceptions.filter((e) => e.severity === 'CRITICAL').length;

  return (
    <div className="p-5 max-w-[1400px] w-full mx-auto space-y-5">
      <div>
        <h1 className="text-base font-semibold text-zinc-100">Operations Overview</h1>
        <p className="text-xs text-zinc-500">Live operational posture across Orders ERP, Support Desk, and Synapse Control Plane.</p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="p-4 rounded border border-zinc-800 bg-[#0c0c0e]">
          <div className="text-xs text-zinc-500">Active Exceptions</div>
          <div className="text-2xl font-semibold font-mono text-zinc-100 mt-1">{exceptions.length}</div>
          <div className="text-[11px] font-mono text-red-400 mt-1">{criticalExceptions} critical</div>
        </div>
        <div className="p-4 rounded border border-zinc-800 bg-[#0c0c0e]">
          <div className="text-xs text-zinc-500">Pending Approvals</div>
          <div className="text-2xl font-semibold font-mono text-amber-400 mt-1">{pendingCount}</div>
          <div className="text-[11px] font-mono text-zinc-500 mt-1">Signed &amp; RBAC-gated</div>
        </div>
        <div className="p-4 rounded border border-zinc-800 bg-[#0c0c0e]">
          <div className="text-xs text-zinc-500">Recorded Investigations</div>
          <div className="text-2xl font-semibold font-mono text-zinc-100 mt-1">{investigations.length}</div>
          <div className="text-[11px] font-mono text-zinc-500 mt-1">Evidence-backed</div>
        </div>
        <div className="p-4 rounded border border-zinc-800 bg-[#0c0c0e]">
          <div className="text-xs text-zinc-500">Connected Systems</div>
          <div className="text-2xl font-semibold font-mono text-emerald-400 mt-1">
            {(health?.orders_erp?.status === 'healthy' ? 1 : 0) + (health?.support_desk?.status === 'healthy' ? 1 : 0)} / 2
          </div>
          <div className="text-[11px] font-mono text-zinc-500 mt-1">Orders ERP &amp; Support Desk</div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-xs font-semibold text-zinc-200">Bounded Multi-Agent Coordination</div>
              <div className="text-[11px] text-zinc-500">Runs SupplyChainAgent + SupportSLAAgent in parallel, then PolicyVerifierAgent.</div>
            </div>
            <button type="button" onClick={onRunMultiAgent} className="px-3 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium shrink-0">
              Run Agents
            </button>
          </div>
          {multiAgentRes && (
            <div className="space-y-1.5 text-xs font-mono">
              {(multiAgentRes.agents || []).map((a: any) => (
                <div key={a.agent} className="flex justify-between p-2 rounded bg-[#09090b] border border-zinc-800">
                  <span className="text-zinc-200">{a.agent}</span>
                  <span className="text-emerald-400">{a.status} · {a.latency_ms} ms</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <div className="text-xs font-semibold text-zinc-200">Proactive Automation Watchdog</div>
              <div className="text-[11px] text-zinc-500">Zero-LLM deterministic exception sweep; stages signed approvals only.</div>
            </div>
            <button type="button" onClick={onRunSweep} className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-100 text-xs font-medium shrink-0">
              Run Sweep
            </button>
          </div>
          <div className="p-2.5 rounded bg-[#09090b] border border-zinc-800 text-xs font-mono text-zinc-400 space-y-1">
            <div>Sweeps run: {automationState?.sweeps_run ?? 0} · Exceptions: {automationState?.last_exceptions_detected ?? 0}</div>
            <div>Last sweep: {automationState?.last_sweep_at || 'Not run yet'}</div>
          </div>
        </div>
      </div>

      <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
        <div className="text-xs font-semibold text-zinc-200">Priority Exceptions Requiring Attention</div>
        <div className="divide-y divide-zinc-800">
          {exceptions.slice(0, 5).map((ex) => (
            <div key={ex.exception_id} className="py-2.5 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span
                    className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                      ex.severity === 'CRITICAL'
                        ? 'bg-red-950/60 text-red-400 border-red-900/70'
                        : 'bg-amber-950/60 text-amber-400 border-amber-900/70'
                    }`}
                  >
                    {ex.severity}
                  </span>
                  <span className="text-xs font-medium text-zinc-100 truncate">{ex.entity}</span>
                </div>
                <p className="text-xs text-zinc-400 mt-0.5">{ex.summary}</p>
              </div>
              {ex.recommended_query && (
                <button
                  type="button"
                  onClick={() => onInvestigate(ex.recommended_query)}
                  className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-xs text-zinc-100 shrink-0"
                >
                  Investigate
                </button>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

export const ExceptionCenterView: React.FC<{
  exceptions: ExceptionItem[];
  onRefresh: () => void;
  onInvestigate: (q: string) => void;
}> = ({ exceptions, onRefresh, onInvestigate }) => (
  <div className="p-5 max-w-[1400px] w-full mx-auto space-y-4">
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-base font-semibold text-zinc-100">Exception Center</h1>
        <p className="text-xs text-zinc-500">Deterministic cross-system anomalies detected across ERP and Support Desk.</p>
      </div>
      <button
        type="button"
        onClick={onRefresh}
        className="px-3 py-1.5 rounded bg-zinc-900 hover:bg-zinc-800 border border-zinc-800 text-xs text-zinc-200 inline-flex items-center gap-1.5"
      >
        <RefreshCw className="w-3.5 h-3.5" />
        <span>Refresh</span>
      </button>
    </div>

    <div className="border border-zinc-800 rounded bg-[#0c0c0e] divide-y divide-zinc-800">
      {exceptions.map((ex) => (
        <div key={ex.exception_id} className="p-4 flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 text-amber-400" />
              <span className="text-xs font-mono text-zinc-400">{ex.type}</span>
              <span className="text-xs font-semibold text-zinc-100">{ex.entity}</span>
            </div>
            <p className="text-xs text-zinc-400">{ex.summary}</p>
          </div>
          {ex.recommended_query && (
            <button
              type="button"
              onClick={() => onInvestigate(ex.recommended_query)}
              className="px-3 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium"
            >
              Open Investigation
            </button>
          )}
        </div>
      ))}
    </div>
  </div>
);

export const Customers360View: React.FC<{
  snapshot: Record<string, any> | null;
  onInvestigateCustomer: (cid: string) => void;
}> = ({ snapshot, onInvestigateCustomer }) => {
  const customers: any[] = snapshot?.orders_erp?.customers || [];
  const orders: any[] = snapshot?.orders_erp?.orders || [];
  const tickets: any[] = snapshot?.support_desk?.tickets || [];

  return (
    <div className="p-5 max-w-[1400px] w-full mx-auto space-y-4">
      <div>
        <h1 className="text-base font-semibold text-zinc-100">Customers 360</h1>
        <p className="text-xs text-zinc-500">Consolidated customer view linking Orders ERP accounts with Support Desk tickets.</p>
      </div>
      <div className="border border-zinc-800 rounded overflow-x-auto bg-[#0c0c0e]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-zinc-800 text-zinc-400 font-mono text-[11px]">
            <tr>
              <th className="px-3 py-2.5">Customer</th>
              <th className="px-3 py-2.5">Tier</th>
              <th className="px-3 py-2.5">Owner</th>
              <th className="px-3 py-2.5 text-right">ARR</th>
              <th className="px-3 py-2.5 text-right">Orders</th>
              <th className="px-3 py-2.5 text-right">Open Tickets</th>
              <th className="px-3 py-2.5 text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/80">
            {customers.map((c) => {
              const cOrders = orders.filter((o) => o.customer_id === c.customer_id);
              const cTickets = tickets.filter((t) => t.customer_id === c.customer_id && t.status !== 'RESOLVED');
              return (
                <tr key={c.customer_id} className="hover:bg-zinc-900/40">
                  <td className="px-3 py-2.5 font-medium text-zinc-100">
                    {c.name} <span className="font-mono text-zinc-500">({c.customer_id})</span>
                  </td>
                  <td className="px-3 py-2.5 text-zinc-300">{c.tier}</td>
                  <td className="px-3 py-2.5 text-zinc-400">{c.account_owner}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-zinc-200">${Number(c.contract_value).toLocaleString()}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-zinc-300">{cOrders.length}</td>
                  <td className="px-3 py-2.5 text-right font-mono text-amber-400">{cTickets.length}</td>
                  <td className="px-3 py-2.5 text-right">
                    <button
                      type="button"
                      onClick={() => onInvestigateCustomer(`Check Customer 360 for ${c.customer_id}`)}
                      className="px-2.5 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-xs"
                    >
                      Inspect
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export const ApprovalsCenterView: React.FC<{
  approvals: ApprovalRecord[];
  authUser: { username: string; role: string } | null;
  onDecide: (id: string, approve: boolean) => void;
  onRefresh: () => void;
}> = ({ approvals, authUser, onDecide, onRefresh }) => {
  return (
    <div className="p-5 max-w-[1400px] w-full mx-auto space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold text-zinc-100">Approval Center</h1>
          <p className="text-xs text-zinc-500">
            HMAC-SHA256 signed, expiring authorization records. Identity &amp; RBAC role are derived server-side from your Bearer JWT.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="px-2.5 py-1 rounded bg-[#0c0c0e] border border-zinc-800 text-xs font-mono text-zinc-300">
            {authUser ? `${authUser.username} (${authUser.role})` : 'Not signed in'}
          </span>
          <button
            type="button"
            onClick={onRefresh}
            className="px-3 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-xs text-zinc-200"
          >
            Refresh
          </button>
        </div>
      </div>

      <div className="space-y-3">
        {approvals.length === 0 && (
          <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-8 text-center text-xs font-mono text-zinc-500">
            No approval records yet. Trigger an SLA mitigation or inventory reorder investigation first.
          </div>
        )}
        {approvals.map((apr) => (
          <div key={apr.approval_id} className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-amber-400" />
                <span className="font-mono text-xs font-semibold text-zinc-100">{apr.approval_id}</span>
                <span className="font-mono text-xs text-zinc-400">· {apr.workflow_name}</span>
              </div>
              <span className="px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900 font-mono text-[11px] text-zinc-300">
                {apr.status}
              </span>
            </div>
            <p className="text-xs text-zinc-300">{apr.summary}</p>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-2 text-[11px] font-mono text-zinc-500">
              <div className="truncate">Action Hash: {apr.action_hash}</div>
              <div className="truncate">Idempotency: {apr.idempotency_key}</div>
              <div>Expires: {apr.expires_at}</div>
            </div>
            {apr.status === 'PENDING_APPROVAL' && (
              <div className="flex items-center gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onDecide(apr.approval_id, true)}
                  className="min-h-[40px] px-4 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-medium inline-flex items-center gap-1.5"
                >
                  <Check className="w-3.5 h-3.5" />
                  <span>Approve &amp; Verify</span>
                </button>
                <button
                  type="button"
                  onClick={() => onDecide(apr.approval_id, false)}
                  className="min-h-[40px] px-4 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs font-medium inline-flex items-center gap-1.5"
                >
                  <X className="w-3.5 h-3.5" />
                  <span>Reject</span>
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};

export const ExecutionsView: React.FC<{
  executions: any[];
  events: any[];
  onRefresh: () => void;
}> = ({ executions, events, onRefresh }) => (
  <div className="p-5 max-w-[1400px] w-full mx-auto space-y-4">
    <div className="flex items-center justify-between">
      <div>
        <h1 className="text-base font-semibold text-zinc-100">Workflow Executions &amp; Post-Execution Verification</h1>
        <p className="text-xs text-zinc-500">Step-by-step execution timeline, verified backend postconditions, and durable event log.</p>
      </div>
      <button type="button" onClick={onRefresh} className="px-3 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-xs text-zinc-200">
        Refresh
      </button>
    </div>

    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div className="space-y-3">
        {executions.map((ex) => (
          <div key={ex.execution_id} className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-semibold text-zinc-100">
                {ex.execution_id} · {ex.workflow_name}
              </span>
              <span className="px-2 py-0.5 rounded border border-zinc-800 bg-zinc-900 font-mono text-[11px] text-zinc-300">
                {ex.status}
              </span>
            </div>
            <div className="space-y-1 text-xs">
              {(ex.steps || []).map((s: any, idx: number) => (
                <div key={idx} className="flex justify-between font-mono text-[11px] text-zinc-400">
                  <span>
                    {idx + 1}. {s.step}
                  </span>
                  <span className={s.status === 'COMPLETED' ? 'text-emerald-400' : 'text-amber-400'}>{s.status}</span>
                </div>
              ))}
            </div>
            {ex.verification?.verifications && (
              <pre className="p-2.5 rounded bg-[#09090b] border border-zinc-800 text-[11px] font-mono text-zinc-300 overflow-x-auto">
                {JSON.stringify(ex.verification.verifications, null, 2)}
              </pre>
            )}
          </div>
        ))}
      </div>

      <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
        <div className="text-xs font-semibold text-zinc-200">Durable Execution Event Log</div>
        <div className="divide-y divide-zinc-800 max-h-[520px] overflow-y-auto">
          {events.map((ev) => (
            <div key={ev.event_id} className="py-2 text-xs font-mono space-y-0.5">
              <div className="flex justify-between text-zinc-300">
                <span>{ev.event_type}</span>
                <span className="text-zinc-500">{ev.timestamp}</span>
              </div>
              <div className="text-[11px] text-zinc-500 truncate">{JSON.stringify(ev.payload)}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  </div>
);
