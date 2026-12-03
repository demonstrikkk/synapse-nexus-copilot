import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type {
  CouncilMessage,
  CouncilOpinion,
  CouncilResult,
  CouncilStatus,
  CouncilVariant,
  Operator,
  Tone,
} from '../types';
import { Icon } from './icons';
import { Badge, Divider, EmptyState, JsonBlock, KeyValue, Meter, Panel, SectionLabel, Stamp, StatusPill } from './ui';

const DECISION_TONE: Record<string, Tone> = {
  PROCEED: 'good',
  CAUTION: 'warn',
  BLOCK: 'bad',
  INSUFFICIENT: 'neutral',
};

const COST_TONE: Record<string, Tone> = {
  LOW: 'good',
  MEDIUM: 'warn',
  HIGH: 'bad',
  VERY_HIGH: 'bad',
};

const STANCE_TONE: Record<string, Tone> = {
  PROCEED: 'good',
  CAUTION: 'warn',
  BLOCK: 'bad',
  INSUFFICIENT: 'neutral',
};

const CATEGORY_LABEL: Record<string, string> = {
  SOURCE_FACT: 'source fact',
  DERIVED: 'derived',
  MODEL_INTERPRETATION: 'interpretation',
  HYPOTHESIS: 'hypothesis',
  RECOMMENDATION: 'recommendation',
};

const EXAMPLES = [
  'Why is the customer Apex Components delayed, and what should we do about it?',
  'Which products are at risk of a stock shortage?',
  'Is issue 1 actually resolved, and what have we told the customer?',
];

function DecisionSeal({ decision }: { decision: string }) {
  const tone = decision === 'BLOCK' ? 'oxblood' : decision === 'PROCEED' ? 'verdigris' : 'brass';
  return <Stamp tone={tone}>{decision || 'PENDING'}</Stamp>;
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="min-w-0">
      <div className="label">{label}</div>
      <div className="mt-1 font-mono text-[12px] tabular-nums text-bone-100">{value}</div>
    </div>
  );
}

function VariantCard({
  variant,
  active,
  onSelect,
}: {
  variant: CouncilVariant;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={`group flex h-full w-full flex-col items-start gap-2 rounded-sm border p-3 text-left transition-all duration-200 ${
        active
          ? 'border-brass-500/50 bg-brass-500/[0.07] shadow-[inset_0_0_0_1px_rgba(196,160,90,0.12)]'
          : 'border-bone-100/10 bg-bone-100/[0.02] hover:border-bone-100/20 hover:bg-bone-100/[0.045]'
      }`}
    >
      <div className="flex w-full items-center justify-between gap-2">
        <span className="font-mono text-[10px] uppercase tracking-[0.12em] text-bone-500">{variant.id}</span>
        <Badge tone={COST_TONE[variant.cost] ?? 'neutral'}>{variant.cost.replace('_', ' ')}</Badge>
      </div>
      <span className={`text-[12px] font-semibold ${active ? 'text-bone-50' : 'text-bone-200'}`}>{variant.name}</span>
      <span className="text-[10.5px] leading-relaxed text-bone-500">{variant.summary}</span>
      <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-1 font-mono text-[9.5px] uppercase tracking-[0.08em] text-bone-500">
        <span>{variant.specialists.length || 1} agent{variant.specialists.length === 1 ? '' : 's'}</span>
        <span>{variant.debate_rounds} rounds</span>
        <span>{variant.expected_llm_calls[0]}–{variant.expected_llm_calls[1]} calls</span>
      </div>
    </button>
  );
}

function OpinionCard({ opinion }: { opinion: CouncilOpinion }) {
  return (
    <article className="rounded-sm border border-bone-100/10 bg-bone-100/[0.02] p-3">
      <header className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-bone-100">{opinion.specialist}</span>
        <Badge tone={STANCE_TONE[opinion.stance] ?? 'neutral'}>{opinion.stance}</Badge>
      </header>
      <div className="mt-2.5">
        <Meter value={opinion.confidence} label="belief" />
      </div>
      {opinion.summary && (
        <p className="mt-2.5 text-[11px] leading-relaxed text-bone-400">{opinion.summary}</p>
      )}
      {opinion.claims.length > 0 && (
        <ul className="mt-2.5 space-y-2">
          {opinion.claims.slice(0, 5).map((claim) => (
            <li key={claim.key} className="border-l border-bone-100/15 pl-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="font-mono text-[9px] uppercase tracking-[0.08em] text-bone-500">
                  {CATEGORY_LABEL[claim.category] ?? claim.category}
                </span>
                {claim.polarity !== 'NEUTRAL' && (
                  <span
                    className={`font-mono text-[9px] uppercase tracking-[0.08em] ${
                      claim.polarity === 'REFUTE' ? 'text-oxblood-400' : 'text-verdigris-400'
                    }`}
                  >
                    {claim.polarity}
                  </span>
                )}
              </div>
              <p className="mt-0.5 text-[11px] leading-snug text-bone-300">{claim.text}</p>
              {claim.evidence_ids.length > 0 && (
                <p className="mt-1 break-words font-mono text-[9px] text-bone-500">{claim.evidence_ids.join(' · ')}</p>
              )}
            </li>
          ))}
        </ul>
      )}
      {opinion.missing_evidence.length > 0 && (
        <p className="mt-2.5 font-mono text-[9.5px] leading-relaxed text-brass-400">
          missing: {opinion.missing_evidence.slice(0, 3).join('; ')}
        </p>
      )}
    </article>
  );
}

function ResultPanel({ result, messages }: { result: CouncilResult; messages: CouncilMessage[] }) {
  const consensus = result.consensus;
  const tone = DECISION_TONE[consensus.decision] ?? 'neutral';
  return (
    <div className="space-y-4">
      <Panel
        title={
          <span className="flex items-center gap-2.5">
            Council verdict
            <Badge tone={tone}>{consensus.decision}</Badge>
          </span>
        }
        subtitle={`${result.variant} · ${result.intent} · ${result.narrative_source}`}
        actions={<DecisionSeal decision={consensus.decision} />}
      >
        <p className="max-w-[92ch] text-[13px] leading-relaxed text-bone-200">{result.answer || result.headline}</p>

        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <Meter value={consensus.agreement} label="agreement" />
          <Meter value={consensus.confidence} label="confidence" />
        </div>

        <Divider className="my-4" />

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <Stat label="evidence" value={result.evidence.length} />
          <Stat label="tool calls" value={result.tool_calls} />
          <Stat label="model calls" value={result.usage.calls ?? 0} />
          <Stat label="tokens" value={(result.usage.total_tokens ?? 0).toLocaleString()} />
          <Stat label="rounds" value={consensus.rounds} />
          <Stat label="elapsed" value={`${(result.elapsed_ms / 1000).toFixed(1)}s`} />
        </div>

        <p className="mt-4 break-words font-mono text-[9.5px] leading-relaxed text-bone-500">{consensus.rationale}</p>
      </Panel>

      {(consensus.conflicts.length > 0 || consensus.dissent.length > 0) && (
        <Panel title="Disagreement on the record" subtitle="Conflicts are never averaged away; they are named." quiet>
          {consensus.conflicts.length > 0 && (
            <ul className="space-y-2.5">
              {consensus.conflicts.map((conflict) => (
                <li key={conflict.key} className="rounded-sm border border-oxblood-500/25 bg-oxblood-500/[0.05] p-2.5">
                  <div className="flex flex-wrap items-center gap-2 font-mono text-[10px] uppercase tracking-[0.08em]">
                    <span className="text-oxblood-300">{conflict.key}</span>
                    <span className="text-verdigris-400">for: {conflict.supporters.join(', ') || '—'}</span>
                    <span className="text-oxblood-400">against: {conflict.refuters.join(', ') || '—'}</span>
                  </div>
                  {conflict.claims.length > 0 && (
                    <p className="mt-1 text-[11px] leading-relaxed text-bone-400">{conflict.claims[0]}</p>
                  )}
                </li>
              ))}
            </ul>
          )}
          {consensus.dissent.length > 0 && (
            <ul className="mt-3 space-y-1">
              {consensus.dissent.map((line) => (
                <li key={line} className="font-mono text-[10px] leading-relaxed text-brass-400">
                  · {line}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      )}

      <Panel
        title="Specialists"
        subtitle="Each opinion is schema-validated; a claim citing an evidence id outside the run is downgraded to a hypothesis."
      >
        {result.opinions.length === 0 ? (
          <EmptyState title="No specialist opinions" hint="This variant does not deliberate." icon="queue" />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {result.opinions.map((opinion) => (
              <OpinionCard key={opinion.specialist} opinion={opinion} />
            ))}
          </div>
        )}
      </Panel>

      {messages.length > 0 && (
        <Panel title="Agent transcript" subtitle="Persisted A2A messages for this run." flush>
          <ol className="max-h-72 divide-y divide-bone-100/[0.06] overflow-auto">
            {messages.map((message) => (
              <li key={message.message_id} className="flex flex-wrap items-baseline gap-x-2 px-4 py-1.5 font-mono text-[10px]">
                <span className="text-bone-500">r{message.round}</span>
                <span className="text-bone-200">{message.sender}</span>
                <span className="text-bone-500">→</span>
                <span className="text-bone-400">{message.recipient}</span>
                <Badge tone="neutral">{message.performative}</Badge>
              </li>
            ))}
          </ol>
        </Panel>
      )}

      {result.limitations.length > 0 && (
        <Panel title="Limitations" quiet>
          <ul className="space-y-1">
            {result.limitations.map((line) => (
              <li key={line} className="text-[11px] leading-relaxed text-brass-400">
                · {line}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

export function CouncilView({ operator }: { operator: Operator }) {
  const [status, setStatus] = useState<CouncilStatus | null>(null);
  const [variant, setVariant] = useState<string>('v3_supervisor');
  const [query, setQuery] = useState(EXAMPLES[0]);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CouncilResult | null>(null);
  const [messages, setMessages] = useState<CouncilMessage[]>([]);
  const [error, setError] = useState<string | null>(null);

  const [forgeArgs, setForgeArgs] = useState<Record<string, Record<string, string>>>({});
  const [forgeBusy, setForgeBusy] = useState<string | null>(null);
  const [forgeNotice, setForgeNotice] = useState<string | null>(null);

  const loadStatus = useCallback(() => {
    api
      .councilStatus()
      .then((data) => {
        setStatus(data);
        setVariant((current) => (data.variants.some((v) => v.id === current) ? current : data.default_variant));
      })
      .catch(() => {
        // If the status call itself fails, degrade to the opt-in panel rather
        // than a red banner. The council is never on the critical path.
        setStatus({
          enabled: false,
          default_variant: 'v3_supervisor',
          tool_forge: false,
          variants: [],
          agents: [],
          forge_catalogue: [],
          forged_tools: [],
          recent_runs: [],
          model: {},
        });
      });
  }, []);

  useEffect(() => {
    loadStatus();
  }, [loadStatus]);

  const run = async () => {
    if (!query.trim() || running) return;
    setRunning(true);
    setError(null);
    setResult(null);
    setMessages([]);
    try {
      const response = await api.councilRun(query.trim(), variant);
      setResult(response);
      const transcript = await api.councilMessages(response.run_id).catch(() => ({ run_id: response.run_id, messages: [] }));
      setMessages(transcript.messages);
      loadStatus();
    } catch (err) {
      setError(String(err));
    } finally {
      setRunning(false);
    }
  };

  const forge = async (capability: string, params: { name: string; type: string }[]) => {
    if (forgeBusy) return;
    setForgeBusy(capability);
    setForgeNotice(null);
    setError(null);
    try {
      const raw = forgeArgs[capability] ?? {};
      const sample: Record<string, unknown> = {};
      for (const param of params) {
        const value = raw[param.name];
        if (value === undefined || value === '') continue;
        sample[param.name] = param.type === 'int' ? Number(value) : value;
      }
      const response = await api.councilForge(capability, sample);
      setForgeNotice(
        `${capability}: ${response.status}${
          response.validation?.ok === true ? ` · live sample ${String(response.validation.sample_size ?? 0)} row(s)` : ''
        }${response.path ? ` · ${response.path}` : ''}`
      );
      loadStatus();
    } catch (err) {
      setError(String(err));
    } finally {
      setForgeBusy(null);
    }
  };

  const approve = async (name: string) => {
    setForgeBusy(name);
    setForgeNotice(null);
    setError(null);
    try {
      const response = await api.councilApproveForge(name);
      setForgeNotice(`${response.name}: ${response.status} by ${response.approved_by}`);
      loadStatus();
    } catch (err) {
      setError(String(err));
    } finally {
      setForgeBusy(null);
    }
  };

  const canApprove = operator.role === 'operations_manager' || operator.role === 'admin';

  return (
    <div className="space-y-4">
      <Panel
        title="Council"
        subtitle="Four specialists deliberate over the same verified evidence, then a deterministic rule set decides. Nothing here mutates a vendor record."
        actions={
          <div className="flex items-center gap-2">
            <StatusPill status={status?.enabled ? 'ENABLED' : 'DISABLED'} />
            <Badge tone="neutral">{status?.default_variant ?? '…'}</Badge>
          </div>
        }
      >
        {!status ? (
          <div className="py-6 text-center font-mono text-[11px] text-bone-500">reading council status…</div>
        ) : !status.enabled ? (
          <div className="space-y-3">
            <EmptyState
              icon="shield"
              title="The council is opt-in and currently disabled"
              hint="The verified single-engine investigation path is the default. Enable the council only when you want to measure the deliberation against it."
            />
            <JsonBlock value={{ NEXUS_COUNCIL_ENABLED: 'true', NEXUS_COUNCIL_DEFAULT_VARIANT: status.default_variant }} />
          </div>
        ) : (
          <>
            <SectionLabel>Pipeline variant</SectionLabel>
            <div className="mt-2 grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
              {status.variants.map((item) => (
                <VariantCard
                  key={item.id}
                  variant={item}
                  active={item.id === variant}
                  onSelect={() => setVariant(item.id)}
                />
              ))}
            </div>

            <div className="mt-4">
              <label htmlFor="council-query" className="label">
                Question
              </label>
              <textarea
                id="council-query"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                rows={2}
                className="field mt-1.5 resize-y"
                placeholder="Ask a cross-system operations question…"
              />
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button type="button" onClick={run} disabled={running || !query.trim()} className="btn btn-primary btn-sm">
                  {running ? 'Deliberating…' : 'Convene council'}
                </button>
                {EXAMPLES.map((example) => (
                  <button
                    key={example}
                    type="button"
                    onClick={() => setQuery(example)}
                    className="font-mono text-[9.5px] uppercase tracking-[0.08em] text-bone-500 transition-colors hover:text-bone-300"
                  >
                    {example.split(',')[0].slice(0, 34)}…
                  </button>
                ))}
              </div>
            </div>
          </>
        )}
      </Panel>

      {error && (
        <div className="panel border-oxblood-500/35 px-4 py-3">
          <p className="break-words font-mono text-[10.5px] leading-relaxed text-oxblood-300">{error}</p>
        </div>
      )}

      {running && (
        <Panel quiet>
          <div className="flex items-center gap-3 py-2">
            <span className="dot animate-pulse text-brass-400" />
            <span className="font-mono text-[11px] text-bone-400">
              specialists are reading evidence, critiquing each other, and resolving conflicts…
            </span>
          </div>
        </Panel>
      )}

      {result && <ResultPanel result={result} messages={messages} />}

      {status?.enabled && status.tool_forge && (
        <Panel
          title="Tool forge"
          subtitle="A missing read can be wrapped from a reviewed catalogue. The forge compiles the module and calls the vendor live; enabling it still needs a human approval."
          actions={<Badge tone="neutral">{status.forge_catalogue.length} catalogue</Badge>}
        >
          <div className="space-y-2.5">
            {status.forge_catalogue.map((entry) => {
              const existing = status.forged_tools.find((tool) => tool.name === entry.name);
              return (
                <div key={entry.capability} className="rounded-sm border border-bone-100/10 bg-bone-100/[0.02] p-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[11px] text-bone-100">{entry.capability}</span>
                        <Badge tone="neutral">{entry.system}</Badge>
                        {existing && <Badge tone={existing.status === 'APPROVED' ? 'good' : 'warn'}>{existing.status}</Badge>}
                      </div>
                      <p className="mt-1 text-[10.5px] leading-relaxed text-bone-500">
                        {entry.title} · <span className="font-mono">{entry.path}</span>
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {entry.params.map((param) => (
                        <input
                          key={param.name}
                          value={forgeArgs[entry.capability]?.[param.name] ?? ''}
                          onChange={(event) =>
                            setForgeArgs((current) => ({
                              ...current,
                              [entry.capability]: { ...(current[entry.capability] ?? {}), [param.name]: event.target.value },
                            }))
                          }
                          className="field w-24 font-mono text-[10px]"
                          placeholder={param.name}
                          aria-label={`${entry.capability} ${param.name}`}
                          inputMode={param.type === 'int' ? 'numeric' : 'text'}
                        />
                      ))}
                      <button
                        type="button"
                        onClick={() => forge(entry.capability, entry.params)}
                        disabled={forgeBusy !== null}
                        className="btn btn-sm"
                      >
                        {forgeBusy === entry.capability ? 'Forging…' : 'Forge'}
                      </button>
                      {existing?.status === 'VALIDATED' && (
                        <button
                          type="button"
                          onClick={() => approve(entry.name)}
                          disabled={!canApprove || forgeBusy !== null}
                          title={canApprove ? 'Approve and register at runtime' : 'Requires operations_manager or admin'}
                          className="btn btn-sm btn-solid"
                        >
                          Approve
                        </button>
                      )}
                    </div>
                  </div>
                  {existing?.status === 'VALIDATED' && (
                    <p className="mt-1.5 font-mono text-[9px] text-verdigris-400">
                      live validation passed · awaiting {canApprove ? 'your approval' : 'an operations_manager'}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
          {forgeNotice && (
            <p className="mt-3 break-words font-mono text-[10px] leading-relaxed text-verdigris-300">{forgeNotice}</p>
          )}
        </Panel>
      )}

      {status?.enabled && status.recent_runs.length > 0 && (
        <Panel title="Recent runs" subtitle="Stored council runs, including token and latency cost." flush>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left">
              <thead>
                <tr className="border-b border-bone-100/10">
                  {['run', 'variant', 'decision', 'agreement', 'tokens', 'elapsed', 'when'].map((head) => (
                    <th key={head} className="label px-3 py-2">
                      {head}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {status.recent_runs.map((row) => (
                  <tr key={row.run_id} className="border-b border-bone-100/[0.05] last:border-0">
                    <td className="px-3 py-2 font-mono text-[10px] text-bone-300">{row.run_id}</td>
                    <td className="px-3 py-2 font-mono text-[10px] text-bone-400">{row.variant}</td>
                    <td className="px-3 py-2">
                      <Badge tone={DECISION_TONE[row.decision] ?? 'neutral'}>{row.decision || '—'}</Badge>
                    </td>
                    <td className="px-3 py-2 font-mono text-[10px] tabular-nums text-bone-300">
                      {row.agreement?.toFixed?.(3) ?? '—'}
                    </td>
                    <td className="px-3 py-2 font-mono text-[10px] tabular-nums text-bone-400">
                      {row.total_tokens?.toLocaleString?.() ?? '—'}
                    </td>
                    <td className="px-3 py-2 font-mono text-[10px] tabular-nums text-bone-400">
                      {(row.elapsed_ms / 1000).toFixed(1)}s
                    </td>
                    <td className="px-3 py-2 font-mono text-[10px] text-bone-500">{row.created_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}

      {status?.enabled && (
        <Panel title="Model roles" quiet>
          <div className="grid gap-4 sm:grid-cols-3">
            <KeyValue label="primary" mono>
              {String(status.model.model || '—')}
            </KeyValue>
            <KeyValue label="fallback" mono>
              {String(status.model.fallback_model || '—')}
            </KeyValue>
            <KeyValue label="semantic retrieval" mono>
              {status.model.semantic ? 'SIE bge-m3' : 'lexical only'}
            </KeyValue>
          </div>
        </Panel>
      )}
    </div>
  );
}
