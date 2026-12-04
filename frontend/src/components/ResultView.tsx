import { Fragment, useState } from 'react';
import type { Investigation, ProposedAction } from '../types';
import { Icon } from './icons';
import { Badge, EmptyState, JsonBlock, KeyValue, Meter, Panel, SectionLabel, StatusPill, statusTone } from './ui';

function factTone(category: string) {
  if (category === 'SOURCE_FACT') return 'good' as const;
  if (category === 'DERIVED') return 'info' as const;
  if (category === 'MODEL_INTERPRETATION') return 'warn' as const;
  if (category === 'HYPOTHESIS') return 'warn' as const;
  if (category === 'RECOMMENDATION') return 'accent' as const;
  if (category === 'VERIFIED_OUTCOME') return 'good' as const;
  return 'neutral' as const;
}

function severityTone(severity: string) {
  const value = severity.toUpperCase();
  if (value === 'HIGH' || value === 'CRITICAL') return 'bad' as const;
  if (value === 'MEDIUM') return 'warn' as const;
  return 'neutral' as const;
}

export function ResultView({
  investigation,
  onPropose,
  proposing,
}: {
  investigation: Investigation;
  onPropose?: (action: ProposedAction) => void;
  proposing?: string | null;
}) {
  const [openEvidence, setOpenEvidence] = useState<string | null>(null);
  const currentEvidence = investigation.evidence.filter((e) => e.retrieval_status === 'CURRENT').length;
  const provenances = Array.from(new Set(investigation.evidence.map((e) => e.provenance).filter(Boolean)));
  const allHostedMcp = provenances.length > 0 && provenances.every((p) => p === 'synapse_hosted_mcp');

  const jumpToEvidence = (id: string) => {
    setOpenEvidence(id);
    window.requestAnimationFrame(() => {
      document.getElementById(`ev-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  };

  return (
    <div className="space-y-3">
      <Panel
        title={investigation.headline}
        subtitle={
          <span className="font-mono">
            {investigation.investigation_id} · {investigation.intent} · {investigation.actor}
          </span>
        }
        actions={<StatusPill status={investigation.status} />}
      >
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_220px]">
          <div className="min-w-0">
            <p className="whitespace-pre-wrap text-[13px] leading-[1.7] text-bone-200">{investigation.answer}</p>
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <Badge tone={investigation.narrative_source === 'MODEL_INTERPRETATION' ? 'warn' : 'neutral'}>
                narrative: {investigation.narrative_source}
              </Badge>
              <Badge tone="neutral">{investigation.tool_calls} tool calls</Badge>
              <Badge tone="neutral">{investigation.elapsed_ms.toFixed(0)} ms</Badge>
              <Badge tone={investigation.model.enabled ? 'info' : 'neutral'}>
                model: {investigation.model.enabled ? investigation.model.model : 'off'}
              </Badge>
            </div>
          </div>

          <div className="space-y-3 rounded-sm border border-bone-100/10 bg-ink-950/50 p-3">
            <Meter value={investigation.confidence} label="confidence (legacy)" />
            <p className="text-[10px] leading-relaxed text-bone-500">{investigation.confidence_meaning}</p>
            <div className="grid grid-cols-2 gap-2 border-t border-bone-100/10 pt-2">
              <KeyValue label="Evidence">{investigation.evidence.length}</KeyValue>
              <KeyValue label="Coverage">
                {investigation.evidence_coverage == null
                  ? '—'
                  : `${Math.round(investigation.evidence_coverage * 100)}%`}
              </KeyValue>
              <KeyValue label="Verified links">
                {investigation.verified_relationships
                  ? `${investigation.verified_relationships.verified}/${investigation.verified_relationships.total}`
                  : '—'}
              </KeyValue>
              <KeyValue label="Current">{investigation.freshness?.current ?? currentEvidence}</KeyValue>
              <KeyValue label="Unknown freshness">{investigation.freshness?.unknown ?? 0}</KeyValue>
              <KeyValue label="Open questions">{investigation.unresolved_questions ?? 0}</KeyValue>
            </div>
            <div className="flex flex-wrap gap-1.5 border-t border-bone-100/10 pt-2">
              {investigation.capability_registry_version != null && (
                <Badge tone="neutral">registry v{investigation.capability_registry_version}</Badge>
              )}
              {investigation.read_mode && <Badge tone="neutral">reads: {investigation.read_mode}</Badge>}
              {provenances.length > 0 && (
                <Badge tone={allHostedMcp ? 'good' : 'warn'}>
                  provenance: {provenances.join(' + ')}
                </Badge>
              )}
              {investigation.answer_reliability && (
                <Badge tone="warn">reliability: {investigation.answer_reliability.status}</Badge>
              )}
            </div>
          </div>
        </div>
      </Panel>

      {investigation.clarification && (
        <Panel title="Needs clarification" actions={<Badge tone="warn">ambiguous entity</Badge>}>
          <JsonBlock value={investigation.clarification} />
        </Panel>
      )}

      {investigation.limitations.length > 0 && (
        <Panel title="Limitations" subtitle="Recorded while the investigation ran. Not hidden from the operator.">
          <ul className="space-y-1.5">
            {investigation.limitations.map((item, index) => (
              <li key={index} className="flex gap-2 text-[11px] leading-relaxed text-brass-200/90">
                <Icon name="alert" size={12} className="mt-[2px] shrink-0 text-brass-500" />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </Panel>
      )}

      {investigation.blast_radius && (
        <Panel
          title="Blast radius"
          subtitle="Deterministic impact: exact product reference → open order lines → customers and exposed value."
          actions={
            <Badge tone={investigation.blast_radius.affected_orders.length > 0 ? 'bad' : 'neutral'}>
              score {investigation.blast_radius.score.toFixed(2)}
            </Badge>
          }
        >
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <KeyValue label="Issue">#{investigation.blast_radius.issue}</KeyValue>
            <KeyValue label="Products">{investigation.blast_radius.products.length}</KeyValue>
            <KeyValue label="Open orders">{investigation.blast_radius.affected_orders.length}</KeyValue>
            <KeyValue label="Customers">{investigation.blast_radius.affected_customers.length}</KeyValue>
            <KeyValue label="Exposed units">{investigation.blast_radius.exposed_units}</KeyValue>
            <KeyValue label="Exposed value">
              {investigation.blast_radius.exposed_value.toLocaleString(undefined, {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            </KeyValue>
            <KeyValue label="Priority">{investigation.blast_radius.priority}</KeyValue>
            <KeyValue label="Verified links">
              {investigation.blast_radius.relationships.filter((r) => r.verification_status === 'VERIFIED').length}
            </KeyValue>
          </div>

          {investigation.blast_radius.formula && (
            <div className="mt-3 rounded-sm border border-bone-100/10 bg-ink-950/50 p-2">
              <SectionLabel>Formula (source records, not an AI score)</SectionLabel>
              <code className="mt-1 block break-words font-mono text-[10px] leading-relaxed text-bone-400">
                {investigation.blast_radius.formula}
              </code>
            </div>
          )}

          {investigation.blast_radius.products.length === 0 && (
            <p className="mt-3 text-[11px] leading-relaxed text-brass-200/90">
              No exact product reference was found in the issue. Nexus refused a name-based guess; add a
              <span className="font-mono"> product:&lt;SKU&gt; </span>
              label or name the SKU explicitly to analyze impact.
            </p>
          )}

          {investigation.blast_radius.affected_orders.length > 0 && (
            <div className="mt-3 space-y-2">
              {investigation.blast_radius.affected_orders.map((order) => (
                <div key={order.order_id} className="rounded-sm border border-bone-100/10 bg-ink-950/40 p-3">
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <Badge tone="warn">{order.status}</Badge>
                    <span className="font-mono text-bone-200">{order.ref}</span>
                    <span className="text-bone-400">{order.customer_name || order.customer_id}</span>
                    <span className="ml-auto font-mono text-[10px] tabular-nums text-bone-500">
                      {order.exposed_units} units · {order.exposed_value.toLocaleString(undefined, {
                        minimumFractionDigits: 2,
                        maximumFractionDigits: 2,
                      })}
                    </span>
                  </div>
                  <p className="mt-1 font-mono text-[10px] text-bone-500">
                    delivery: {order.delivery_date || 'not set'} ·{' '}
                    {order.products.map((p) => `${p.ref || p.product_id} x${p.qty}`).join(', ')}
                  </p>
                </div>
              ))}
            </div>
          )}
        </Panel>
      )}

      <Panel title="Findings" subtitle="Each claim carries its fact classification and the evidence it rests on.">
        {investigation.findings.length === 0 ? (
          <EmptyState
            title="No findings were produced."
            hint="The investigation completed without enough retrieved evidence to state a finding."
          />
        ) : (
          <div className="space-y-2">
            {investigation.findings.map((finding) => (
              <div key={finding.finding_id} className="rounded-sm border border-bone-100/10 bg-ink-950/40 p-3">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone={severityTone(finding.severity)}>{finding.severity}</Badge>
                  <Badge tone={factTone(finding.fact_category)}>{finding.fact_category}</Badge>
                  <Badge tone="neutral">{finding.finding_type}</Badge>
                  <span className="ml-auto font-mono text-[10px] tabular-nums text-bone-500">
                    risk {finding.risk_score.toFixed(2)}
                  </span>
                </div>
                <p className="mt-2 text-[12px] leading-relaxed text-bone-200">{finding.claim}</p>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {finding.evidence_ids.length === 0 ? (
                    <span className="font-mono text-[10px] text-bone-500">no evidence ids</span>
                  ) : (
                    finding.evidence_ids.map((id) => (
                      <button
                        key={id}
                        type="button"
                        onClick={() => jumpToEvidence(id)}
                        className="rounded-sm border border-bone-100/[0.08] bg-bone-100/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-bone-300 transition-colors hover:border-brass-400/50 hover:text-brass-300"
                        title={`Inspect ${id} in Evidence ledger`}
                      >
                        {id}
                      </button>
                    ))
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      {investigation.correlations.length > 0 && (
        <Panel title="Cross-system correlations">
          <div className="space-y-2">
            {investigation.correlations.map((correlation) => (
              <div
                key={correlation.correlation_id}
                className="rounded-sm border border-bone-100/10 bg-ink-950/40 p-3"
              >
                <div className="flex flex-wrap items-center gap-2 text-[11px] text-bone-300">
                  <Badge tone={correlation.verified ? 'good' : 'warn'}>
                    {correlation.verified ? 'verified' : 'unverified'}
                  </Badge>
                  {correlation.classification && (
                    <Badge tone="neutral">{correlation.classification}</Badge>
                  )}
                  <span className="font-mono">
                    {correlation.left_system}:{correlation.left_record}
                  </span>
                  <Icon name="arrowRight" size={11} className="text-bone-500" />
                  <span className="font-mono">
                    {correlation.right_system}:{correlation.right_record}
                  </span>
                  <span className="ml-auto font-mono text-[10px] tabular-nums text-bone-500">
                    conf {correlation.confidence.toFixed(2)}
                  </span>
                </div>
                <p className="mt-1 font-mono text-[10px] text-bone-500">method: {correlation.method}</p>
              </div>
            ))}
          </div>
        </Panel>
      )}

      {investigation.recommendations.length > 0 && (
        <Panel title="Recommendations">
          <div className="space-y-2">
            {investigation.recommendations.map((recommendation) => (
              <div
                key={recommendation.recommendation_id}
                className="rounded-sm border border-bone-100/10 bg-ink-950/40 p-3"
              >
                <div className="flex items-center gap-2">
                  <Badge tone="accent">{recommendation.risk} risk</Badge>
                  <span className="font-mono text-[10px] text-bone-500">{recommendation.recommendation_id}</span>
                </div>
                <p className="mt-1.5 text-[12px] text-bone-200">{recommendation.summary}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-bone-500">{recommendation.rationale}</p>
              </div>
            ))}
          </div>
        </Panel>
      )}

      <Panel
        title="Proposed actions"
        subtitle="Nothing here has run. Each action must be proposed, approved by an authorised role, then executed and re-verified."
        actions={
          investigation.proposed_actions.length > 0 ? (
            <Badge tone="accent">{investigation.proposed_actions.length} staged</Badge>
          ) : undefined
        }
      >
        {investigation.proposed_actions.length === 0 ? (
          <EmptyState
            title="No mutation proposed."
            hint="This investigation is read-only or did not reach an action threshold."
          />
        ) : (
          <div className="space-y-2">
            {investigation.proposed_actions.map((action) => (
              <div
                key={action.action_id}
                className="relative rounded-sm border border-brass-500/25 bg-brass-500/[0.035] p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="accent" icon="seal">
                    {action.action_type}
                  </Badge>
                  <span className="font-mono text-[10px] text-bone-500">{action.action_id}</span>
                  <span className="font-mono text-[10px] text-bone-300">
                    {action.target_system}:{action.target_record}
                  </span>
                  <div className="ml-auto">
                    {onPropose && (
                      <button
                        type="button"
                        disabled={proposing === action.action_id}
                        onClick={() => onPropose(action)}
                        className="btn btn-primary btn-sm"
                      >
                        {proposing === action.action_id ? 'Proposing…' : 'Propose for approval'}
                      </button>
                    )}
                  </div>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-bone-400">{action.rationale}</p>
                <div className="mt-2">
                  <SectionLabel>parameters</SectionLabel>
                  <div className="mt-1">
                    <JsonBlock value={action.parameters} />
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel
        title="Evidence ledger"
        subtitle="Every record retrieved, with freshness, retrieval status and provenance."
        actions={<Badge tone="neutral">{investigation.evidence.length} records</Badge>}
        flush
      >
        {investigation.evidence.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No evidence retrieved." />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-[11px]">
              <thead className="border-b border-bone-100/10">
                <tr className="label">
                  <th className="px-3 py-2 font-medium">Evidence</th>
                  <th className="px-3 py-2 font-medium">Record</th>
                  <th className="px-3 py-2 font-medium">Freshness</th>
                  <th className="px-3 py-2 font-medium">Retrieval</th>
                  <th className="px-3 py-2 font-medium">Fact class</th>
                  <th className="px-3 py-2 font-medium">Provenance</th>
                  <th className="px-3 py-2 font-medium">Retrieved</th>
                </tr>
              </thead>
              <tbody>
                {investigation.evidence.map((evidence) => (
                  <Fragment key={evidence.evidence_id}>
                    <tr
                      id={`ev-${evidence.evidence_id}`}
                      className={`cursor-pointer border-b border-bone-100/[0.06] align-top transition-colors duration-150 hover:bg-bone-100/[0.035] ${
                        openEvidence === evidence.evidence_id ? 'bg-bone-100/[0.03]' : ''
                      }`}
                      onClick={() => setOpenEvidence(openEvidence === evidence.evidence_id ? null : evidence.evidence_id)}
                    >
                      <td className="px-3 py-2">
                        <span className="flex items-center gap-1.5 font-mono text-bone-400">
                          <Icon
                            name="chevron"
                            size={11}
                            className={`shrink-0 text-bone-500 transition-transform duration-200 ${
                              openEvidence === evidence.evidence_id ? 'rotate-180' : ''
                            }`}
                          />
                          {evidence.evidence_id}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <div className="font-mono text-bone-200">{evidence.source_record_id}</div>
                        <div className="text-[10px] text-bone-500">
                          {evidence.source_system} · {evidence.record_type}
                        </div>
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={statusTone(evidence.freshness)}>{evidence.freshness}</Badge>
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={statusTone(evidence.retrieval_status)}>{evidence.retrieval_status}</Badge>
                      </td>
                      <td className="px-3 py-2">
                        <Badge tone={factTone(evidence.fact_classification)}>{evidence.fact_classification}</Badge>
                      </td>
                      <td className="px-3 py-2 font-mono text-[10px] text-bone-500">{evidence.provenance}</td>
                      <td className="px-3 py-2 font-mono text-[10px] text-bone-500">{evidence.retrieved_at}</td>
                    </tr>
                    {openEvidence === evidence.evidence_id && (
                      <tr className="border-b border-bone-100/[0.06] bg-ink-950/60">
                        <td colSpan={7} className="px-3 py-3">
                          <div className="mb-2 flex flex-wrap gap-3 font-mono text-[10px] text-bone-500">
                            <span>tool: {evidence.tool}</span>
                            <span>hash: {evidence.content_hash.slice(0, 24)}…</span>
                            <span>source updated: {evidence.source_updated_at || 'unknown'}</span>
                          </div>
                          <JsonBlock value={evidence.observed} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {investigation.steps.length > 0 && (
        <Panel title="Tool timeline" flush>
          <div>
            {investigation.steps.map((step) => (
              <div
                key={`${step.step}-${step.capability}`}
                className="flex flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-2 text-[11px] first:border-t-0"
              >
                <span className="w-6 font-mono tabular-nums text-bone-500">{String(step.step).padStart(2, '0')}</span>
                <span className="font-mono text-bone-200">{step.capability}</span>
                <StatusPill status={step.status} />
                <span className="font-mono text-[10px] tabular-nums text-bone-500">{step.latency_ms} ms</span>
                <span className="ml-auto max-w-[46%] truncate font-mono text-[10px] text-bone-500">
                  {JSON.stringify(step.arguments)}
                </span>
              </div>
            ))}
          </div>
        </Panel>
      )}
    </div>
  );
}
