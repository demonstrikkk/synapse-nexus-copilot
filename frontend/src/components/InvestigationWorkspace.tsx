import React, { useState } from 'react';
import { Play, AlertTriangle, FileCheck2, SlidersHorizontal, ArrowRight } from 'lucide-react';
import { api } from '../api';
import type { CopilotResult, SimulationResult } from '../types';

const PRESETS = [
  {
    label: 'Delayed Shipments & SLA Impact',
    query: 'Which customers are affected by delayed shipments, and have they raised a support ticket?',
  },
  {
    label: 'Mitigate SHP-9042 (Signed Approval)',
    query: 'Resolve delayed shipment SHP-9042: escalate open tickets and issue SLA credits',
  },
  {
    label: 'Low-Stock PO Replenishment',
    query: 'Find items running low on stock and draft a supplier reorder plan',
  },
  {
    label: 'Customer 360: Apex Robotics',
    query: 'Check Customer 360 for Apex Robotics CUST-101',
  },
];

interface Props {
  query: string;
  setQuery: (q: string) => void;
  running: boolean;
  streamStatus: string | null;
  result: CopilotResult | null;
  onRunQuery: (q: string) => void;
  onNavigateApprovals: () => void;
}

export const InvestigationWorkspace: React.FC<Props> = ({
  query,
  setQuery,
  running,
  streamStatus,
  result,
  onRunQuery,
  onNavigateApprovals,
}) => {
  const [selectedEvidenceIdx, setSelectedEvidenceIdx] = useState(0);
  const [simDays, setSimDays] = useState(3);
  const [simShipment, setSimShipment] = useState('SHP-9042');
  const [simResult, setSimResult] = useState<SimulationResult | null>(null);
  const [simLoading, setSimLoading] = useState(false);

  const evidence = result?.evidence || [];
  const activeEv = evidence[selectedEvidenceIdx] ?? evidence[0] ?? null;

  const runSimulation = async () => {
    setSimLoading(true);
    try {
      const res = await api.simulateDelay(simShipment, simDays);
      setSimResult(res);
    } finally {
      setSimLoading(false);
    }
  };

  return (
    <div className="flex-1 grid grid-cols-1 xl:grid-cols-12 min-h-0">
      {/* LEFT PANEL: Investigation Scope & Query */}
      <div className="xl:col-span-3 border-b xl:border-b-0 xl:border-r border-zinc-800 bg-[#0c0c0e] p-4 space-y-4 flex flex-col">
        <div>
          <div className="text-[11px] font-mono text-zinc-500 uppercase">Investigation Query</div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              setSelectedEvidenceIdx(0);
              onRunQuery(query);
            }}
            className="mt-2 space-y-2"
          >
            <textarea
              rows={3}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-full bg-[#09090b] border border-zinc-800 focus:border-zinc-500 focus:outline-none rounded p-2.5 text-xs text-zinc-100 placeholder-zinc-600"
              placeholder="Describe operational issue..."
            />
            <button
              type="submit"
              disabled={running}
              className="w-full min-h-[40px] rounded bg-zinc-100 hover:bg-white text-zinc-950 font-medium text-xs inline-flex items-center justify-center gap-1.5 disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{running ? 'Investigating...' : 'Run Investigation'}</span>
            </button>
          </form>
        </div>

        <div className="space-y-1.5">
          <div className="text-[11px] font-mono text-zinc-500 uppercase">Presets</div>
          {PRESETS.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => {
                setQuery(p.query);
                setSelectedEvidenceIdx(0);
                onRunQuery(p.query);
              }}
              className="w-full text-left px-2.5 py-2 rounded text-xs bg-zinc-900 hover:bg-zinc-800 text-zinc-300 border border-zinc-800 transition-colors"
            >
              {p.label}
            </button>
          ))}
        </div>

        {result && (
          <div className="border-t border-zinc-800 pt-3 space-y-2 text-xs">
            <div className="text-[11px] font-mono text-zinc-500 uppercase">Scope &amp; Metadata</div>
            <div className="flex justify-between">
              <span className="text-zinc-500">ID</span>
              <span className="font-mono text-zinc-200">{result.investigation_id}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-zinc-500">Intent</span>
              <span className="font-mono text-zinc-300">{result.intent}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-zinc-500">Latency</span>
              <span className="font-mono text-zinc-300">{result.total_latency_ms} ms</span>
            </div>
            <div className="flex justify-between">
              <span className="text-zinc-500">Evidence Records</span>
              <span className="font-mono text-zinc-300">{evidence.length}</span>
            </div>
          </div>
        )}
      </div>

      {/* CENTER PANEL: Findings, Impact, Risk & What-If Simulator */}
      <div className="xl:col-span-5 border-b xl:border-b-0 xl:border-r border-zinc-800 p-5 space-y-5 overflow-y-auto">
        {running && (
          <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-2">
            <div className="text-xs font-mono text-zinc-300">{streamStatus || 'Collecting cross-system evidence...'}</div>
            <div className="h-1.5 bg-zinc-900 rounded overflow-hidden">
              <div className="h-full w-1/2 bg-zinc-400 animate-pulse" />
            </div>
          </div>
        )}

        {!running && result && (
          <>
            {result.limitations?.length > 0 && (
              <div className="border border-amber-900/70 bg-amber-950/30 rounded p-3 space-y-1">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-amber-400">
                  <AlertTriangle className="w-4 h-4" />
                  <span>Degraded Mode — Verification Limitation</span>
                </div>
                {result.limitations.map((lim, i) => (
                  <p key={i} className="text-xs text-amber-200/90">
                    {lim}
                  </p>
                ))}
              </div>
            )}

            <div>
              <h1 className="text-base font-semibold text-zinc-100">{result.headline}</h1>
              <p className="text-sm text-zinc-300 mt-1.5 leading-relaxed">{result.answer}</p>
            </div>

            {result.pending_approval && (
              <div className="border border-amber-900/70 bg-amber-950/20 rounded p-3.5 flex items-center justify-between gap-3">
                <div className="text-xs space-y-0.5">
                  <div className="font-mono font-semibold text-amber-400">
                    Signed Approval Created: {result.pending_approval.approval_id}
                  </div>
                  <div className="text-zinc-400 font-mono text-[11px] truncate max-w-xs">
                    {result.pending_approval.action_hash}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onNavigateApprovals}
                  className="px-3 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium inline-flex items-center gap-1 shrink-0"
                >
                  <span>Review in Approvals</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              </div>
            )}

            {result.intent === 'cross_system_delay_correlation' && Array.isArray(result.data?.affected_rows) && (
              <div className="border border-zinc-800 rounded overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-[#0c0c0e] border-b border-zinc-800 text-zinc-400 font-mono text-[11px]">
                    <tr>
                      <th className="px-3 py-2 font-medium">Customer</th>
                      <th className="px-3 py-2 font-medium">Order / Ship</th>
                      <th className="px-3 py-2 font-medium">Risk (0-100)</th>
                      <th className="px-3 py-2 font-medium">Tickets</th>
                      <th className="px-3 py-2 font-medium text-right">Exposure</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-800/80">
                    {result.data.affected_rows.map((row: any) => (
                      <tr key={row.order_id} className="hover:bg-zinc-900/40">
                        <td className="px-3 py-2 text-zinc-100 font-medium">
                          {row.customer_name} <span className="text-zinc-500">({row.tier})</span>
                        </td>
                        <td className="px-3 py-2 font-mono text-zinc-300">
                          {row.order_id} · {row.shipment_id}
                        </td>
                        <td className="px-3 py-2 font-mono">
                          <span
                            className={`px-1.5 py-0.5 rounded text-[11px] border ${
                              row.risk.level === 'CRITICAL'
                                ? 'bg-red-950/60 text-red-400 border-red-900/70'
                                : 'bg-amber-950/60 text-amber-400 border-amber-900/70'
                            }`}
                          >
                            {row.risk.score} ({row.risk.level})
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          {!row.tickets_verified ? (
                            <span className="text-amber-400 font-mono text-[11px]">Unverified</span>
                          ) : row.tickets?.length ? (
                            row.tickets.map((t: any) => (
                              <span key={t.ticket_id} className="font-mono text-[11px] text-zinc-200 mr-1">
                                {t.ticket_id}
                              </span>
                            ))
                          ) : (
                            <span className="text-zinc-500">None</span>
                          )}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-zinc-200">
                          {row.estimated_sla_credit !== null ? `$${Number(row.estimated_sla_credit).toLocaleString()}` : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* Read-Only What-If Operational Simulator */}
            <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-4 space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-200">
                  <SlidersHorizontal className="w-3.5 h-3.5 text-zinc-400" />
                  <span>What-If Delay Simulator (Read-Only)</span>
                </div>
                <span className="text-[11px] font-mono text-zinc-500">0 DB writes</span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  value={simShipment}
                  onChange={(e) => setSimShipment(e.target.value)}
                  className="bg-[#09090b] border border-zinc-800 rounded px-2.5 py-1.5 text-xs font-mono text-zinc-200"
                >
                  <option value="SHP-9042">SHP-9042</option>
                  <option value="SHP-9055">SHP-9055</option>
                  <option value="SHP-9070">SHP-9070</option>
                </select>
                <select
                  value={simDays}
                  onChange={(e) => setSimDays(Number(e.target.value))}
                  className="bg-[#09090b] border border-zinc-800 rounded px-2.5 py-1.5 text-xs font-mono text-zinc-200"
                >
                  <option value={1}>+1 extra day</option>
                  <option value={3}>+3 extra days</option>
                  <option value={5}>+5 extra days</option>
                </select>
                <button
                  type="button"
                  onClick={runSimulation}
                  disabled={simLoading}
                  className="px-3 py-1.5 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-100 text-xs font-medium"
                >
                  {simLoading ? 'Simulating...' : 'Simulate Impact'}
                </button>
              </div>
              {simResult && !('error' in simResult) && (
                <div className="grid grid-cols-3 gap-2 text-xs pt-1">
                  <div className="p-2 rounded bg-[#09090b] border border-zinc-800">
                    <div className="text-[10px] text-zinc-500">Current Exposure</div>
                    <div className="font-mono text-zinc-200">${simResult.current_total_exposure.toLocaleString()}</div>
                  </div>
                  <div className="p-2 rounded bg-[#09090b] border border-zinc-800">
                    <div className="text-[10px] text-zinc-500">Simulated (+{simResult.extra_delay_days}d)</div>
                    <div className="font-mono text-amber-400">${simResult.simulated_total_exposure.toLocaleString()}</div>
                  </div>
                  <div className="p-2 rounded bg-[#09090b] border border-zinc-800">
                    <div className="text-[10px] text-zinc-500">Delta</div>
                    <div className="font-mono text-red-400">+${simResult.exposure_delta.toLocaleString()}</div>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* RIGHT PANEL: Verifiable Evidence Records */}
      <div className="xl:col-span-4 bg-[#0c0c0e] flex flex-col">
        <div className="px-4 py-3 border-b border-zinc-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <FileCheck2 className="w-4 h-4 text-zinc-400" />
            <div>
              <div className="text-xs font-semibold text-zinc-200">Evidence Records</div>
              <div className="text-[11px] font-mono text-zinc-500">SHA-256 content-hashed sources</div>
            </div>
          </div>
          <span className="text-[11px] font-mono text-zinc-400">{evidence.length} records</span>
        </div>

        <div className="divide-y divide-zinc-800 border-b border-zinc-800 max-h-64 overflow-y-auto">
          {evidence.map((ev, idx) => (
            <button
              key={ev.evidence_id}
              type="button"
              onClick={() => setSelectedEvidenceIdx(idx)}
              className={`w-full text-left px-4 py-2.5 text-xs space-y-1 transition-colors ${
                selectedEvidenceIdx === idx ? 'bg-zinc-900' : 'hover:bg-zinc-900/50'
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-zinc-200">{ev.source_system}</span>
                <span
                  className={`px-1.5 py-0.5 rounded text-[10px] font-mono border ${
                    ev.freshness === 'CURRENT'
                      ? 'bg-emerald-950/50 text-emerald-400 border-emerald-900/70'
                      : 'bg-red-950/50 text-red-400 border-red-900/70'
                  }`}
                >
                  {ev.freshness}
                </span>
              </div>
              <div className="font-mono text-[11px] text-zinc-400 truncate">{ev.source_endpoint}</div>
            </button>
          ))}
        </div>

        <div className="p-4 flex-1 overflow-y-auto">
          {activeEv ? (
            <div className="space-y-2.5">
              <div className="text-[11px] font-mono text-zinc-400 space-y-0.5">
                <div>ID: {activeEv.evidence_id}</div>
                <div>Retrieved: {activeEv.retrieved_at}</div>
                <div className="truncate">Hash: {activeEv.content_hash}</div>
              </div>
              <pre className="p-2.5 rounded bg-[#09090b] border border-zinc-800 text-[11px] font-mono text-zinc-300 overflow-x-auto max-h-80">
                {JSON.stringify(activeEv.observed, null, 2)}
              </pre>
            </div>
          ) : (
            <div className="text-xs font-mono text-zinc-600 text-center py-10">No evidence selected</div>
          )}
        </div>
      </div>
    </div>
  );
};
