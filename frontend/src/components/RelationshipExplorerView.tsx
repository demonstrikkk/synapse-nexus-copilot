import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { RelationshipResponse } from '../types';
import { Badge, EmptyState, Panel, StatusPill } from './ui';

const FILTERS = ['', 'VERIFIED', 'PENDING', 'REJECTED'] as const;

export function RelationshipExplorerView({ onInvestigate }: { onInvestigate: (text: string) => void }) {
  const [data, setData] = useState<RelationshipResponse | null>(null);
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>('');
  const [issue, setIssue] = useState('1');
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.relationships(filter || undefined));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, [filter]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-4">
      <Panel
        title="Relationship and impact explorer"
        subtitle="Only explicit codes, labels or references become edges. A name in prose stays a pending candidate and is never counted as verified impact."
        actions={
          <Badge tone={(data?.summary.pending ?? 0) > 0 ? 'warn' : 'good'}>
            {data?.summary.verified ?? 0} verified · {data?.summary.pending ?? 0} pending
          </Badge>
        }
      >
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-0 flex-1">
            <label htmlFor="impact-issue" className="label">
              Compute impact for a Gitea issue
            </label>
            <input
              id="impact-issue"
              className="field mt-1 max-w-[220px]"
              value={issue}
              inputMode="numeric"
              onChange={(event) => setIssue(event.target.value.replace(/[^0-9]/g, ''))}
              placeholder="issue number"
            />
          </div>
          <button
            type="button"
            className="btn btn-solid"
            disabled={!issue.trim()}
            onClick={() => onInvestigate(`What is the blast radius of issue ${issue.trim()}?`)}
          >
            Open deterministic blast radius
          </button>
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-bone-500">
          The blast radius is issue → exact product → open order lines. It is calculated with a published
          formula, and the answer is marked incomplete when no exact product reference is found.
        </p>
      </Panel>

      <Panel
        title="Relationship graph"
        subtitle="Stored in the control plane. No graph database is required at this scale."
        actions={
          <div className="flex flex-wrap gap-1.5">
            {FILTERS.map((value) => (
              <button
                key={value || 'all'}
                type="button"
                className={`btn btn-sm ${filter === value ? 'border-brass-500/50 text-brass-200' : ''}`}
                aria-pressed={filter === value}
                onClick={() => setFilter(value)}
              >
                {value || 'all'}
              </button>
            ))}
          </div>
        }
        flush
      >
        {error && (
          <div role="alert" className="border-b border-oxblood-500/30 bg-oxblood-500/[0.08] px-4 py-2 font-mono text-[10px] text-oxblood-300">
            {error}
          </div>
        )}
        {!data || data.relationships.length === 0 ? (
          <div className="p-4">
            <EmptyState
              icon="link"
              title="No relationship edges recorded."
              hint="Run a blast-radius or customer-360 investigation. A verified edge appears only after an exact identifier match."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[11px]">
              <thead className="border-b border-bone-100/10">
                <tr className="label">
                  <th className="px-4 py-2 font-medium">Source</th>
                  <th className="px-3 py-2 font-medium">Target</th>
                  <th className="px-3 py-2 font-medium">Type</th>
                  <th className="px-3 py-2 font-medium">Method</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-4 py-2 font-medium">Investigation</th>
                </tr>
              </thead>
              <tbody>
                {data.relationships.map((row) => (
                  <tr key={row.relationship_id} className="border-b border-bone-100/[0.06] last:border-b-0">
                    <td className="px-4 py-2 font-mono text-bone-200">
                      {row.source_system}:{row.source_object_type} {row.source_record_id}
                    </td>
                    <td className="px-3 py-2 font-mono text-bone-200">
                      {row.target_system}:{row.target_object_type} {row.target_record_id}
                    </td>
                    <td className="px-3 py-2 text-bone-400">{row.relationship_type}</td>
                    <td className="px-3 py-2 font-mono text-[10px] text-bone-500">{row.match_method}</td>
                    <td className="px-3 py-2">
                      <StatusPill status={row.verification_status} />
                    </td>
                    <td className="px-4 py-2 font-mono text-[10px] text-bone-500">
                      {row.investigation_id || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
