import { useState } from 'react';
import { api } from '../api';
import type { Approval, ApprovalDecision, Execution, Operator, VerificationCheck } from '../types';
import { Icon } from './icons';
import { Badge, EmptyState, JsonBlock, KeyValue, Panel, SectionLabel, StatusPill, statusTone } from './ui';

function Checks({ checks }: { checks: VerificationCheck[] }) {
  return (
    <div className="grid gap-1 sm:grid-cols-2">
      {checks.map((check) => (
        <div
          key={check.check}
          className={`flex items-start gap-2 rounded-sm border px-2 py-1.5 text-[10px] ${
            check.passed
              ? 'border-verdigris-500/25 bg-verdigris-500/[0.05]'
              : 'border-oxblood-500/30 bg-oxblood-500/[0.06]'
          }`}
        >
          <Icon
            name={check.passed ? 'check' : 'cross'}
            size={11}
            className={`mt-[1px] shrink-0 ${check.passed ? 'text-verdigris-400' : 'text-oxblood-400'}`}
          />
          <div className="min-w-0">
            <div className="font-mono text-bone-300">{check.check}</div>
            {(check.expected !== undefined || check.actual !== undefined) && (
              <div className="mt-0.5 break-words font-mono text-[9px] leading-relaxed text-bone-500">
                expected {JSON.stringify(check.expected)} · actual {JSON.stringify(check.actual)}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

export function ApprovalsView({
  approvals,
  operator,
  onRefresh,
}: {
  approvals: Approval[];
  operator: Operator | null;
  onRefresh: () => void;
}) {
  const [decisions, setDecisions] = useState<Record<string, ApprovalDecision>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const decide = async (approval: Approval, approve: boolean) => {
    setBusy(approval.approval_id);
    setError(null);
    try {
      const decision = await api.decideApproval(approval.approval_id, approve);
      setDecisions((previous) => ({ ...previous, [approval.approval_id]: decision }));
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const pending = approvals.filter((approval) => approval.status === 'PENDING_APPROVAL');
  const decided = approvals.filter((approval) => approval.status !== 'PENDING_APPROVAL');

  const renderApproval = (approval: Approval) => {
    const decision = decisions[approval.approval_id];
    const execution = decision?.execution ?? null;
    return (
      <div
        key={approval.approval_id}
        className={`relative rounded-sm border bg-ink-950/40 p-3 ${
          approval.status === 'PENDING_APPROVAL' ? 'border-brass-500/25' : 'border-bone-100/10'
        }`}
      >
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill status={approval.status} />
          <span className="font-mono text-[11px] text-bone-200">{approval.workflow_name}</span>
          <span className="font-mono text-[10px] text-bone-500">{approval.approval_id}</span>
          <span className="ml-auto font-mono text-[10px] text-bone-500">expires {approval.expires_at}</span>
        </div>
        <p className="mt-1.5 text-[11.5px] leading-relaxed text-bone-400">{approval.summary}</p>

        <dl className="mt-2.5 grid gap-2 border-t border-bone-100/[0.08] pt-2.5 sm:grid-cols-3">
          <KeyValue label="Requested by" mono>
            {approval.requested_by}
          </KeyValue>
          <KeyValue label="Approved by" mono>
            {approval.approved_by ? `${approval.approved_by} (${approval.approver_role})` : '—'}
          </KeyValue>
          <KeyValue label="Required role" mono>
            {approval.required_roles.length > 0 ? approval.required_roles.join(' / ') : '—'}
          </KeyValue>
          <KeyValue label="Action hash" mono>
            {approval.action_hash.slice(0, 30)}…
          </KeyValue>
          <KeyValue label="Signature" mono>
            {approval.approval_signature.slice(0, 30)}…
          </KeyValue>
          <KeyValue label="Idempotency" mono>
            {approval.idempotency_key.slice(0, 18)}…
          </KeyValue>
        </dl>

        <div className="mt-2.5 space-y-1.5">
          {approval.planned_actions.map((action, index) => (
            <div key={index} className="rounded-sm border border-bone-100/[0.08] bg-ink-900/60 p-2">
              <div className="flex flex-wrap items-center gap-2 text-[10px]">
                <Badge tone="accent">{action.action_type}</Badge>
                <span className="font-mono text-bone-400">
                  {action.target_system}:{action.target_record}
                </span>
              </div>
              <div className="mt-1">
                <JsonBlock value={action.parameters} maxHeight="10rem" />
              </div>
            </div>
          ))}
        </div>

        {(Object.keys(approval.pre_state).length > 0 || Object.keys(approval.expected_after).length > 0) && (
          <details className="group mt-2 border-t border-bone-100/[0.08] pt-2">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 text-bone-500 transition-colors hover:text-bone-300">
              <Icon
                name="chevron"
                size={11}
                className="transition-transform duration-200 group-open:rotate-180"
              />
              <span className="label">Pre-state and expected post-state</span>
            </summary>
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              <div>
                <SectionLabel>pre_state</SectionLabel>
                <div className="mt-1">
                  <JsonBlock value={approval.pre_state} maxHeight="10rem" />
                </div>
              </div>
              <div>
                <SectionLabel>expected_after</SectionLabel>
                <div className="mt-1">
                  <JsonBlock value={approval.expected_after} maxHeight="10rem" />
                </div>
              </div>
            </div>
            <div className="mt-2 break-all font-mono text-[10px] text-bone-500">
              idempotency_key {approval.idempotency_key}
            </div>
          </details>
        )}

        {approval.status === 'PENDING_APPROVAL' && (
          <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-bone-100/[0.08] pt-2.5">
            <button
              type="button"
              disabled={busy === approval.approval_id}
              onClick={() => decide(approval, true)}
              className="btn btn-primary btn-sm"
            >
              <Icon name="seal" size={12} />
              {busy === approval.approval_id ? 'Executing…' : 'Approve and execute'}
            </button>
            <button
              type="button"
              disabled={busy === approval.approval_id}
              onClick={() => decide(approval, false)}
              className="btn btn-danger btn-sm"
            >
              Reject
            </button>
            <span className="text-[10px] leading-relaxed text-bone-500">
              Signed in as {operator ? `${operator.username} (${operator.role})` : 'unknown'}. RBAC is enforced by the
              backend.
            </span>
          </div>
        )}

        {execution && (
          <div className="mt-2.5 rounded-sm border border-bone-100/[0.08] bg-ink-900/60 p-2">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill status={execution.status} />
              <span className="font-mono text-[10px] text-bone-500">{execution.execution_id}</span>
              <Badge tone={execution.verification.verified ? 'good' : 'bad'}>
                {execution.verification.verified ? 'postcondition verified' : 'verification failed'}
              </Badge>
            </div>
            {execution.verification.error && (
              <p className="mt-1 font-mono text-[10px] text-oxblood-300">{execution.verification.error}</p>
            )}
            {execution.verification.checks && execution.verification.checks.length > 0 && (
              <div className="mt-1.5">
                <Checks checks={execution.verification.checks} />
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-3">
      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-sm border border-oxblood-500/35 bg-oxblood-500/[0.08] px-3 py-2 text-[11px] leading-relaxed text-oxblood-300"
        >
          <Icon name="alert" size={12} className="mt-[2px] shrink-0" />
          <span className="break-words">{error}</span>
        </div>
      )}

      <Panel
        title="Pending approvals"
        subtitle="A proposal is validated against the current record, dry-run, canonically hashed and signed, then executed and re-fetched for verification."
        actions={<Badge tone={pending.length ? 'warn' : 'neutral'}>{pending.length} pending</Badge>}
      >
        {pending.length === 0 ? (
          <EmptyState
            icon="seal"
            title="No approvals waiting."
            hint="Propose an action from an investigation to start the lifecycle."
          />
        ) : (
          <div className="space-y-2">{pending.map(renderApproval)}</div>
        )}
      </Panel>

      <Panel
        title="Decision history"
        subtitle="Rejected, expired and executed approvals. Executed ones carry their verification result."
        flush
      >
        {decided.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No decided approvals." />
          </div>
        ) : (
          <div className="space-y-2 p-4">{decided.map(renderApproval)}</div>
        )}
      </Panel>
    </div>
  );
}

export function ExecutionsView({
  executions,
  receipts,
}: {
  executions: Execution[];
  receipts: Record<string, unknown>[];
}) {
  return (
    <div className="space-y-3">
      <Panel
        title="Workflow executions"
        subtitle="Every mutation is re-fetched from the source system and checked against its postconditions."
        flush
      >
        {executions.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No executions recorded." />
          </div>
        ) : (
          <div>
            {executions.map((execution) => (
              <div key={execution.execution_id} className="border-t border-bone-100/[0.06] px-4 py-3 first:border-t-0">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusPill status={execution.status} />
                  <span className="font-mono text-[11px] text-bone-200">{execution.action_type}</span>
                  <span className="font-mono text-[10px] text-bone-500">{execution.execution_id}</span>
                  <Badge tone={execution.verification.verified ? 'good' : 'bad'}>
                    {execution.verification.verified ? 'verified' : 'unverified'}
                  </Badge>
                  <span className="ml-auto font-mono text-[10px] text-bone-500">{execution.updated_at}</span>
                </div>
                {execution.verification.error && (
                  <p className="mt-1 font-mono text-[10px] text-oxblood-300">{execution.verification.error}</p>
                )}
                {execution.verification.checks && execution.verification.checks.length > 0 && (
                  <div className="mt-2">
                    <Checks checks={execution.verification.checks} />
                  </div>
                )}
                <details className="group mt-2">
                  <summary className="flex cursor-pointer list-none items-center gap-1.5 text-bone-500 transition-colors hover:text-bone-300">
                    <Icon name="chevron" size={11} className="transition-transform duration-200 group-open:rotate-180" />
                    <span className="label">steps</span>
                  </summary>
                  <div className="mt-1.5 space-y-1">
                    {execution.steps.map((step, index) => (
                      <div key={index} className="flex items-center gap-2 text-[10px]">
                        <Badge tone={statusTone(step.status)}>{step.status}</Badge>
                        <span className="font-mono text-bone-400">{step.step}</span>
                      </div>
                    ))}
                  </div>
                </details>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel
        title="Action receipts"
        subtitle="Written after a verified mutation. This is the audit trail, not a progress indicator."
        actions={<Badge tone="neutral">{receipts.length}</Badge>}
        flush
      >
        {receipts.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No receipts." />
          </div>
        ) : (
          <div className="space-y-2 p-4">
            {receipts.map((receipt, index) => (
              <JsonBlock key={index} value={receipt} />
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
