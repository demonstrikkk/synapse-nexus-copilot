import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { Investigation, InvestigationSummary, ProposedAction, StatusResponse, StreamEvent } from '../types';
import { ResultView } from './ResultView';
import { Icon } from './icons';
import { Badge, Divider, EmptyState, Panel, SectionLabel, StatusPill } from './ui';

const EXAMPLES = [
  'Why is Apex Components delayed, and is there an open support issue?',
  'Which products are at risk of a stock shortage?',
  'Give me the full picture on customer Apex Components.',
  'A customer escalated on issue 2 — what is the cross-system status?',
];

function eventLine(event: StreamEvent): { label: string; detail: string } {
  const type = event.type;
  if (type === 'investigation.started') return { label: 'started', detail: String(event.query ?? '') };
  if (type === 'intent.classified') return { label: 'intent', detail: String(event.intent ?? '') };
  if (type === 'investigation.plan_created') return { label: 'plan', detail: String(event.objective ?? '') };
  if (type === 'tool.call_started')
    return { label: 'tool', detail: `${event.capability} ${JSON.stringify(event.arguments ?? {})}` };
  if (type === 'evidence.recorded')
    return { label: 'evidence', detail: `${event.record_type ?? ''} ${event.source_record_id ?? ''}` };
  if (type === 'finding.computed') return { label: 'finding', detail: String(event.finding_type ?? '') };
  if (type === 'recommendation.created')
    return { label: 'recommendation', detail: `${(event.recommendations as unknown[])?.length ?? 0} created` };
  if (type === 'investigation.completed') return { label: 'completed', detail: `confidence ${event.confidence}` };
  if (type === 'investigation.failed') return { label: 'failed', detail: String(event.error ?? '') };
  return { label: type, detail: '' };
}

export function WorkbenchView({
  status,
  seed,
  onApprovalsChanged,
}: {
  status: StatusResponse | null;
  seed?: { text: string; nonce: number };
  onApprovalsChanged: () => void;
}) {
  const [query, setQuery] = useState(EXAMPLES[0]);
  const [running, setRunning] = useState(false);
  const [events, setEvents] = useState<StreamEvent[]>([]);
  const [result, setResult] = useState<Investigation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<InvestigationSummary[]>([]);
  const [proposing, setProposing] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const closeRef = useRef<(() => void) | null>(null);
  const traceRef = useRef<HTMLDivElement | null>(null);

  const refreshHistory = useCallback(() => {
    api
      .listInvestigations()
      .then((response) => setHistory(response.investigations))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    refreshHistory();
    return () => {
      if (closeRef.current) closeRef.current();
    };
  }, [refreshHistory]);

  const run = async (text: string) => {
    if (!text.trim() || running) return;
    if (closeRef.current) closeRef.current();
    setRunning(true);
    setError(null);
    setNotice(null);
    setEvents([]);
    setResult(null);
    closeRef.current = await api.streamInvestigation(text, {
      onEvent: (event) => setEvents((previous) => [...previous, event]),
      onResult: (investigation) => {
        setResult(investigation);
        setRunning(false);
        refreshHistory();
      },
      onError: (message) => {
        setError(message);
        setRunning(false);
      },
    });
  };

  const open = async (id: string) => {
    try {
      const response = await api.getInvestigation(id);
      setResult(response.investigation);
      setEvents([]);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const seedNonce = seed?.nonce ?? 0;
  useEffect(() => {
    if (!seedNonce || !seed?.text) return;
    setQuery(seed.text);
    run(seed.text);
    // Intentionally keyed on the nonce only: each seed should run once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seedNonce]);

  useEffect(() => {
    const node = traceRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [events]);

  const propose = async (action: ProposedAction) => {
    if (!result) return;
    setProposing(action.action_id);
    setError(null);
    try {
      const approval = await api.proposeApproval(result.investigation_id, action.action_id);
      setNotice(`Approval ${approval.approval_id} created (${approval.status}). It now needs an authorised approver.`);
      onApprovalsChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setProposing(null);
    }
  };

  const missing = status?.missing_live_requirements ?? [];

  return (
    <div className="space-y-3">
      {missing.length > 0 && (
        <div className="panel border-brass-500/30 bg-brass-500/[0.05] px-4 py-3">
          <p className="flex items-center gap-2 text-[12px] font-medium text-brass-200">
            <Icon name="alert" size={13} className="shrink-0 text-brass-400" />
            Live systems are not fully configured.
          </p>
          <ul className="mt-1.5 space-y-0.5 pl-[21px]">
            {missing.map((item) => (
              <li key={item} className="font-mono text-[10.5px] leading-relaxed text-brass-300/80">
                {item}
              </li>
            ))}
          </ul>
        </div>
      )}

      <Panel
        title="New investigation"
        subtitle="Ask a cross-system question. The backend plans bounded tool calls, records evidence, and proposes actions — it never executes them here."
        actions={<Badge tone={running ? 'info' : 'neutral'}>{running ? 'running' : 'idle'}</Badge>}
      >
        <label htmlFor="investigation-query" className="sr-only">
          Investigation query
        </label>
        <textarea
          id="investigation-query"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') run(query);
          }}
          rows={2}
          className="field resize-none leading-relaxed"
          placeholder="Ask about fulfilment, inventory, a customer, or a support escalation…"
        />

        <div className="mt-2.5 flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => run(query)} disabled={running || !query.trim()} className="btn btn-solid">
            {running ? 'Investigating…' : 'Run investigation'}
            {!running && <Icon name="arrowRight" size={13} />}
          </button>
          <span className="font-mono text-[10px] text-bone-500">ctrl+enter</span>
        </div>

        <div className="mt-2.5 border-t border-bone-100/[0.07] pt-2.5">
          <span className="label">try</span>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {EXAMPLES.map((example) => (
              <button
                key={example}
                type="button"
                onClick={() => {
                  setQuery(example);
                  run(example);
                }}
                disabled={running}
                className="rounded-sm border border-bone-100/10 px-2 py-1 text-left text-[10px] leading-relaxed text-bone-500 transition-colors duration-150 hover:border-bone-100/25 hover:text-bone-200 disabled:opacity-40"
              >
                {example}
              </button>
            ))}
          </div>
        </div>
      </Panel>

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-sm border border-oxblood-500/35 bg-oxblood-500/[0.08] px-3 py-2 text-[11px] leading-relaxed text-oxblood-300"
        >
          <Icon name="alert" size={12} className="mt-[2px] shrink-0" />
          <span className="break-words">{error}</span>
        </div>
      )}
      {notice && (
        <div className="flex items-start gap-2 rounded-sm border border-verdigris-500/35 bg-verdigris-500/[0.08] px-3 py-2 text-[11px] leading-relaxed text-verdigris-300">
          <Icon name="check" size={12} className="mt-[2px] shrink-0" />
          <span className="break-words">{notice}</span>
        </div>
      )}

      {events.length > 0 && (
        <Panel
          title="Live trace"
          actions={<Badge tone={running ? 'info' : 'neutral'}>{running ? 'streaming' : 'closed'}</Badge>}
          flush
        >
          <div ref={traceRef} className="max-h-56 overflow-y-auto">
            {events.map((event, index) => {
              const line = eventLine(event);
              return (
                <div
                  key={`${index}-${event.type}`}
                  className="strike-row flex items-center gap-2 border-t border-bone-100/[0.06] px-4 py-1.5 font-mono text-[10px] first:border-t-0"
                  style={{ ['--row-index' as string]: Math.min(index, 8) }}
                >
                  <span className="w-6 shrink-0 tabular-nums text-bone-500">
                    {String(event.sequence ?? index + 1).padStart(2, '0')}
                  </span>
                  <span className="w-[156px] shrink-0 truncate uppercase tracking-[0.08em] text-brass-400/80">
                    {line.label}
                  </span>
                  <span className="truncate text-bone-400">{line.detail}</span>
                </div>
              );
            })}
          </div>
        </Panel>
      )}

      {result ? (
        <ResultView investigation={result} onPropose={propose} proposing={proposing} />
      ) : (
        !running && (
          <EmptyState
            icon="investigate"
            title="No investigation loaded."
            hint="Run a query above or open one from the history below."
          />
        )
      )}

      <Panel
        title="Investigation history"
        actions={<span className="label">{history.length} on record</span>}
        flush
      >
        {history.length === 0 ? (
          <p className="px-4 py-3 font-mono text-[10px] text-bone-500">No investigations on record yet.</p>
        ) : (
          <ul>
            {history.map((item) => (
              <li key={item.investigation_id}>
                <button
                  type="button"
                  onClick={() => open(item.investigation_id)}
                  className="flex w-full flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-2 text-left transition-colors duration-150 hover:bg-bone-100/[0.04]"
                >
                  <span className="font-mono text-[10px] text-bone-500">{item.investigation_id}</span>
                  <span className="min-w-0 flex-1 truncate text-[11.5px] text-bone-200">
                    {item.headline || item.query}
                  </span>
                  <StatusPill status={item.status} />
                  <span className="font-mono text-[10px] tabular-nums text-bone-400">
                    {item.confidence.toFixed(2)}
                  </span>
                  <span className="font-mono text-[10px] text-bone-500">
                    {item.evidence}e/{item.findings}f/{item.proposed_actions}a
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Divider />
      <div className="flex items-center gap-3">
        <SectionLabel>boundary</SectionLabel>
        <p className="text-[10.5px] leading-relaxed text-bone-500">
          Investigation is read-only. A proposal is a record, not an action.
        </p>
      </div>
    </div>
  );
}
