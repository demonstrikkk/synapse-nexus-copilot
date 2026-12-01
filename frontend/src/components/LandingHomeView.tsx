import React from 'react';
import { ArrowRight, ShieldCheck, Layers, Cpu, CheckCircle2, Lock } from 'lucide-react';
import type { HealthResponse } from '../types';

interface Props {
  health: HealthResponse | null;
  exceptionsCount: number;
  pendingApprovals: number;
  onEnterWorkbench: () => void;
  onEnterOverview: () => void;
}

export const LandingHomeView: React.FC<Props> = ({
  health,
  exceptionsCount,
  pendingApprovals,
  onEnterWorkbench,
  onEnterOverview,
}) => {
  const ordersOk = health?.orders_erp?.status === 'healthy';
  const supportOk = health?.support_desk?.status === 'healthy';

  return (
    <div className="min-h-screen bg-[#09090b] text-zinc-100 flex flex-col">
      {/* Top Bar */}
      <header className="h-14 border-b border-zinc-800/80 px-6 flex items-center justify-between max-w-[1400px] w-full mx-auto">
        <div className="flex items-center gap-2.5">
          <div className="w-6 h-6 rounded bg-zinc-100 text-zinc-950 flex items-center justify-center font-bold text-xs font-mono">
            S
          </div>
          <span className="font-semibold text-sm tracking-tight">SYNAPSE NEXUS</span>
          <span className="text-xs font-mono text-zinc-500 hidden sm:inline">v3.2 · 2nd Brain Labs</span>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden md:inline-flex items-center gap-1.5 text-xs font-mono text-zinc-400">
            <span className={`w-1.5 h-1.5 rounded-full ${ordersOk && supportOk ? 'bg-emerald-500' : 'bg-amber-500'}`} />
            {ordersOk && supportOk ? '2 Legacy Systems Connected' : 'Checking Backends'}
          </span>
          <button
            type="button"
            onClick={onEnterWorkbench}
            className="min-h-[38px] px-4 py-1.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-xs font-medium inline-flex items-center gap-1.5 transition-colors"
          >
            <span>Open Workbench</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </header>

      {/* Hero Section */}
      <main className="flex-1 max-w-[1400px] w-full mx-auto px-6 py-14 space-y-16">
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-10 items-center">
          <div className="lg:col-span-7 space-y-6">
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded border border-zinc-800 bg-[#0c0c0e] text-[11px] font-mono text-zinc-400">
              <span>2nd Brain Labs × Geek Room</span>
              <span className="text-zinc-700">|</span>
              <span className="text-zinc-200">Bounded Enterprise MCP Platform</span>
            </div>

            <h1 className="text-3xl sm:text-5xl font-semibold tracking-tight text-zinc-100 leading-[1.1]">
              Connect legacy systems to AI agents without rewriting code or risking production.
            </h1>

            <p className="text-sm sm:text-base text-zinc-400 leading-relaxed max-w-2xl">
              Over 40% of enterprise agentic AI projects fail from governance gaps, context debt, and unauthenticated MCP
              tool sprawl. Synapse Nexus wraps untouched ERP and Support systems with persistent MCP sessions,
              deterministic SLA math, SHA-256 evidence provenance, and HMAC-signed human approvals.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                onClick={onEnterWorkbench}
                className="min-h-[44px] px-5 py-2.5 rounded bg-zinc-100 hover:bg-white text-zinc-950 text-sm font-medium inline-flex items-center gap-2 transition-colors"
              >
                <span>Launch Investigation Workspace</span>
                <ArrowRight className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={onEnterOverview}
                className="min-h-[44px] px-5 py-2.5 rounded bg-[#0c0c0e] hover:bg-zinc-900 border border-zinc-800 text-zinc-200 text-sm font-medium transition-colors"
              >
                Operations Overview ({exceptionsCount} exceptions · {pendingApprovals} approvals)
              </button>
            </div>
          </div>

          {/* Right: Live Architectural Stack Card */}
          <div className="lg:col-span-5 border border-zinc-800 rounded bg-[#0c0c0e] p-5 space-y-4">
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <span className="text-xs font-mono text-zinc-400 uppercase">Live Control Plane</span>
              <span className="text-xs font-mono text-emerald-400">Production Hardened</span>
            </div>
            <div className="space-y-2.5 text-xs">
              {[
                {
                  layer: '1. Bounded Multi-Agent',
                  detail: 'SupplyChainAgent + SupportSLAAgent + PolicyVerifierAgent',
                },
                {
                  layer: '2. Security & Signing',
                  detail: 'HS256 JWT RBAC + HMAC-SHA256 Approval Signatures',
                },
                {
                  layer: '3. Persistent MCP Hub',
                  detail: 'Long-lived stdio sessions + CLOSED/OPEN/HALF_OPEN breakers',
                },
                {
                  layer: '4. Untouched Backends',
                  detail: 'Orders ERP (:8101) & Support Desk (:8102) w/ idempotency keys',
                },
              ].map((item) => (
                <div key={item.layer} className="p-3 rounded border border-zinc-800/80 bg-[#09090b] space-y-0.5">
                  <div className="font-mono font-medium text-zinc-200">{item.layer}</div>
                  <div className="text-zinc-500">{item.detail}</div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Three Pillars */}
        <section className="grid grid-cols-1 md:grid-cols-3 gap-5 border-t border-zinc-800/80 pt-10">
          <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-5 space-y-2.5">
            <ShieldCheck className="w-5 h-5 text-zinc-300" />
            <h2 className="text-sm font-semibold text-zinc-100">Evidence-Backed Intelligence</h2>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Every finding links to SHA-256 hashed source records with retrieval timestamps, freshness state, and
              explicit degraded-mode reporting when an upstream system goes offline.
            </p>
          </div>
          <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-5 space-y-2.5">
            <Lock className="w-5 h-5 text-zinc-300" />
            <h2 className="text-sm font-semibold text-zinc-100">Authenticated &amp; Idempotent Actions</h2>
            <p className="text-xs text-zinc-400 leading-relaxed">
              LLMs never compute SLA credits or execute writes directly. Mutations require JWT-authenticated manager
              authorization, HMAC signature checks, and unique database idempotency keys.
            </p>
          </div>
          <div className="border border-zinc-800 rounded bg-[#0c0c0e] p-5 space-y-2.5">
            <Cpu className="w-5 h-5 text-zinc-300" />
            <h2 className="text-sm font-semibold text-zinc-100">Zero-Rewrite Legacy Integration</h2>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Both FastAPI + SQLite backends remain 100% free of MCP code. Composed workflows cut MCP round-trips by
              over 80% compared to granular tool selection.
            </p>
          </div>
        </section>

        {/* Market Proof Strip */}
        <section className="border border-zinc-800 rounded bg-[#0c0c0e] p-5 grid grid-cols-1 sm:grid-cols-4 gap-4 text-xs">
          <div>
            <div className="font-mono text-zinc-500">MARKET PROBLEM (GARTNER)</div>
            <div className="text-zinc-200 font-medium mt-1">40%+ agentic projects risk cancellation from governance &amp; cost failures</div>
          </div>
          <div>
            <div className="font-mono text-zinc-500">MCP SECURITY GAP</div>
            <div className="text-zinc-200 font-medium mt-1">38–41% of surveyed MCP servers lack authentication</div>
          </div>
          <div>
            <div className="font-mono text-zinc-500">SYNAPSE SOLUTION</div>
            <div className="text-zinc-200 font-medium mt-1 inline-flex items-center gap-1">
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
              <span>Deterministic policy + RBAC + Stage 7 verification</span>
            </div>
          </div>
          <div>
            <div className="font-mono text-zinc-500">PROTOCOL</div>
            <div className="text-zinc-200 font-medium mt-1 inline-flex items-center gap-1">
              <Layers className="w-3.5 h-3.5 text-zinc-400" />
              <span>MCP stdio + Live SSE + Controlled AST Registry</span>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
};
