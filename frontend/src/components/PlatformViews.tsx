import React from 'react';
import { Activity, Copy, GitBranch, Zap } from 'lucide-react';
import type { BenchmarkResponse, CircuitBreakerStat, WireTraceEvent } from '../types';

export const IntegrationsView: React.FC<{
  integrationsData: Record<string, any> | null;
  onDiscover: () => void;
  onApproveRoute: (routeId: string) => void;
}> = ({ integrationsData, onDiscover, onApproveRoute }) => {
  const integrations: any[] = integrationsData?.integrations || [];
  const routes: any[] = integrationsData?.candidate_routes || [];
  const audits: any[] = integrationsData?.audit_events || [];

  return (
    <div className="p-5 max-w-[1400px] w-full mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold text-zinc-100">Integration Registry &amp; Controlled Route Discovery</h1>
          <p className="text-xs text-zinc-500">
            AST route discovery registers candidate endpoints as PENDING_APPROVAL without mutating source files.
          </p>
        </div>
        <button
          type="button"
          onClick={onDiscover}
          className="min-h-[40px] px-3 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium inline-flex items-center gap-1.5"
        >
          <GitBranch className="w-3.5 h-3.5" />
          <span>Scan AST &amp; Update Registry</span>
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {integrations.map((item) => (
          <div key={item.integration_id} className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-semibold text-zinc-100">{item.integration_id}</span>
              <span className="px-2 py-0.5 rounded bg-emerald-950/50 border border-emerald-900/70 text-emerald-400 font-mono text-[10px]">
                {item.status}
              </span>
            </div>
            <div className="text-xs text-zinc-300">{item.display_name}</div>
            <div className="text-[11px] font-mono text-zinc-500">
              v{item.version} · {item.transport}
            </div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
          <div className="text-xs font-semibold text-zinc-200">Candidate Route Registry ({routes.length})</div>
          <div className="divide-y divide-zinc-800 max-h-80 overflow-y-auto">
            {routes.map((r) => (
              <div key={r.route_id} className="py-2 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <span className="font-mono text-zinc-200">
                    {r.method} {r.path}
                  </span>
                  <div className="text-[11px] font-mono text-zinc-500">{r.service}</div>
                </div>
                {r.status === 'PENDING_APPROVAL' ? (
                  <button
                    type="button"
                    onClick={() => onApproveRoute(r.route_id)}
                    className="px-2.5 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-[11px] shrink-0"
                  >
                    Approve
                  </button>
                ) : (
                  <span className="font-mono text-[11px] text-emerald-400 shrink-0">{r.status}</span>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
          <div className="text-xs font-semibold text-zinc-200">Append-Only Audit Log</div>
          <div className="divide-y divide-zinc-800 max-h-80 overflow-y-auto">
            {audits.map((a) => (
              <div key={a.audit_id} className="py-2 text-xs font-mono space-y-0.5">
                <div className="flex justify-between text-zinc-300">
                  <span>
                    {a.action} ({a.actor_role})
                  </span>
                  <span className="text-zinc-500">{a.outcome}</span>
                </div>
                <div className="text-[11px] text-zinc-500 truncate">{a.resource} · {a.timestamp}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};

export const BenchmarkView: React.FC<{
  benchmark: BenchmarkResponse | null;
  running: boolean;
  onRun: () => void;
}> = ({ benchmark, running, onRun }) => {
  const maxMs = benchmark
    ? Math.max(benchmark.composed_workflow.median_ms, benchmark.granular_tools.median_ms, benchmark.deterministic_baseline.median_ms, 1)
    : 1;

  return (
    <div className="p-5 max-w-[1200px] w-full mx-auto space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-base font-semibold text-zinc-100">Track 2: 3-Way Architectural Benchmark</h1>
          <p className="text-xs text-zinc-500">
            Compares Composed Workflow vs. Granular Tools vs. Deterministic HTTP Baseline across N=3 runs on SHP-9042.
          </p>
        </div>
        <button
          type="button"
          onClick={onRun}
          disabled={running}
          className="min-h-[40px] px-4 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
        >
          <Zap className="w-3.5 h-3.5" />
          <span>{running ? 'Running...' : 'Run 3-Way Benchmark'}</span>
        </button>
      </div>

      {benchmark && (
        <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-5 space-y-4">
          {[
            {
              label: 'A. Composed Workflow (1 Smart MCP Tool + Approval Gate)',
              calls: `${benchmark.composed_workflow.tool_calls} MCP call`,
              ms: benchmark.composed_workflow.median_ms,
              p95: benchmark.composed_workflow.p95_ms,
              color: 'bg-amber-500',
            },
            {
              label: 'B. Granular Agent (Many Auto-Mode MCP Tools)',
              calls: `${benchmark.granular_tools.tool_calls} MCP calls`,
              ms: benchmark.granular_tools.median_ms,
              p95: benchmark.granular_tools.p95_ms,
              color: 'bg-zinc-500',
            },
            {
              label: 'C. Deterministic HTTP Baseline (No MCP Overhead)',
              calls: `${benchmark.deterministic_baseline.http_calls} HTTP calls`,
              ms: benchmark.deterministic_baseline.median_ms,
              p95: benchmark.deterministic_baseline.p95_ms,
              color: 'bg-emerald-500',
            },
          ].map((row) => (
            <div key={row.label} className="space-y-1.5">
              <div className="flex justify-between text-xs">
                <span className="text-zinc-200 font-medium">{row.label}</span>
                <span className="font-mono text-zinc-400">
                  {row.calls} · median {row.ms} ms (p95 {row.p95} ms)
                </span>
              </div>
              <div className="h-2.5 bg-zinc-900 rounded overflow-hidden">
                <div className={`h-full ${row.color}`} style={{ width: `${Math.max(3, (row.ms / maxMs) * 100)}%` }} />
              </div>
            </div>
          ))}
          <div className="grid grid-cols-3 gap-3 pt-2 text-center">
            <div className="p-3 rounded border border-zinc-800 bg-[#09090b]">
              <div className="text-[11px] text-zinc-500">Call Reduction</div>
              <div className="text-base font-semibold font-mono text-amber-400">{benchmark.call_reduction_pct}%</div>
            </div>
            <div className="p-3 rounded border border-zinc-800 bg-[#09090b]">
              <div className="text-[11px] text-zinc-500">Speedup vs Granular</div>
              <div className="text-base font-semibold font-mono text-emerald-400">{benchmark.speedup_vs_granular}x</div>
            </div>
            <div className="p-3 rounded border border-zinc-800 bg-[#09090b]">
              <div className="text-[11px] text-zinc-500">Sample Size</div>
              <div className="text-base font-semibold font-mono text-zinc-200">N = {benchmark.sample_size}</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export const ObservabilityView: React.FC<{
  circuits: CircuitBreakerStat[];
  traces: WireTraceEvent[];
  mcpConfig: Record<string, any> | null;
  onNotify: (msg: string) => void;
}> = ({ circuits, traces, mcpConfig, onNotify }) => (
  <div className="p-5 max-w-[1400px] w-full mx-auto space-y-5">
    <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
      <div className="flex items-center gap-2">
        <Activity className="w-4 h-4 text-zinc-400" />
        <h2 className="text-sm font-semibold text-zinc-100">MCP Server Circuit Breakers (CLOSED / OPEN / HALF_OPEN)</h2>
      </div>
      <div className="border border-zinc-800 rounded overflow-x-auto bg-[#09090b]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-zinc-800 text-zinc-400 font-mono text-[11px]">
            <tr>
              <th className="px-3 py-2">Server</th>
              <th className="px-3 py-2">State</th>
              <th className="px-3 py-2 text-right">Calls</th>
              <th className="px-3 py-2 text-right">Errors</th>
              <th className="px-3 py-2 text-right">Avg Latency</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-800/80">
            {circuits.map((c) => (
              <tr key={c.server}>
                <td className="px-3 py-2 font-mono text-zinc-200">{c.server}</td>
                <td className="px-3 py-2 font-mono text-emerald-400">{c.state}</td>
                <td className="px-3 py-2 text-right font-mono text-zinc-300">{c.total_calls}</td>
                <td className="px-3 py-2 text-right font-mono text-zinc-400">{c.errors}</td>
                <td className="px-3 py-2 text-right font-mono text-zinc-300">{c.avg_latency_ms} ms</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>

    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
        <div className="text-xs font-semibold text-zinc-200">Recent JSON-RPC Wire Trace ({traces.length})</div>
        <pre className="p-3 rounded bg-[#09090b] border border-zinc-800 text-[11px] font-mono text-zinc-300 overflow-x-auto max-h-80">
          {JSON.stringify(traces, null, 2)}
        </pre>
      </div>
      <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
        <div className="flex items-center justify-between">
          <div className="text-xs font-semibold text-zinc-200">MCP Client Config</div>
          <button
            type="button"
            onClick={() => {
              if (!mcpConfig) return;
              navigator.clipboard?.writeText(JSON.stringify(mcpConfig, null, 2));
              onNotify('Copied MCP config');
            }}
            className="px-2.5 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-xs text-zinc-200 inline-flex items-center gap-1"
          >
            <Copy className="w-3 h-3" />
            <span>Copy</span>
          </button>
        </div>
        <pre className="p-3 rounded bg-[#09090b] border border-zinc-800 text-[11px] font-mono text-zinc-300 overflow-x-auto max-h-80">
          {mcpConfig ? JSON.stringify(mcpConfig, null, 2) : 'Loading...'}
        </pre>
      </div>
    </div>
  </div>
);
