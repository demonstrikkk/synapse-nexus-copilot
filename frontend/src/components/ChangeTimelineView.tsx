import { useCallback, useEffect, useState } from 'react';
import { api } from '../api';
import type { ChangeImpact, SourceChangeEvent } from '../types';
import { Badge, EmptyState, Panel, StatusPill } from './ui';

function fmt(value: string | null | undefined): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString([], { hour12: false });
}

export function ChangeTimelineView({ onInvestigate }: { onInvestigate: (text: string) => void }) {
  const [events, setEvents] = useState<SourceChangeEvent[]>([]);
  const [source, setSource] = useState<'all' | 'dolibarr' | 'gitea'>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [impacts, setImpacts] = useState<Record<string, ChangeImpact>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const response = await api.listChanges(source === 'all' ? undefined : source);
      setEvents(response.events);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [source]);

  useEffect(() => {
    load();
  }, [load]);

  const expand = async (event: SourceChangeEvent) => {
    if (openId === event.event_id) {
      setOpenId(null);
      return;
    }
    setOpenId(event.event_id);
    if (impacts[event.event_id]) return;
    try {
      const response = await api.getChange(event.event_id);
      setImpacts((current) => ({ ...current, [event.event_id]: response.impact }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const refresh = async (event: SourceChangeEvent) => {
    setBusyId(event.event_id);
    try {
      const response = await api.refreshChange(event.event_id);
      setImpacts((current) => ({ ...current, [event.event_id]: response.impact }));
      setEvents((current) =>
        current.map((item) => (item.event_id === event.event_id ? response.event : item))
      );
      setOpenId(event.event_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  };

  const outOfOrder = events.filter((event) => event.status === 'OUT_OF_ORDER').length;
  const pending = events.filter((event) => event.status === 'ACCEPTED').length;

  return (
    <div className="space-y-4">
      <Panel
        title="Change timeline"
        subtitle="Deduplicated, ordered vendor change events. Each event is recorded once; an out-of-order delivery is kept and marked rather than silently reordered."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={outOfOrder > 0 ? 'warn' : 'good'}>{outOfOrder} out of order</Badge>
            <Badge tone="neutral">{pending} awaiting impact</Badge>
            <button type="button" className="btn btn-sm" onClick={load} disabled={loading}>
              {loading ? 'Refreshing…' : 'Refresh'}
            </button>
          </div>
        }
        flush
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-bone-100/10 px-4 py-2.5">
          <span className="label">Source</span>
          {(['all', 'dolibarr', 'gitea'] as const).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => setSource(value)}
              aria-pressed={source === value}
              className={`btn btn-sm ${source === value ? 'border-brass-500/50 text-brass-200' : ''}`}
            >
              {value}
            </button>
          ))}
        </div>

        {error && (
          <div role="alert" className="border-b border-oxblood-500/30 bg-oxblood-500/[0.08] px-4 py-2 font-mono text-[10px] text-oxblood-300">
            {error}
          </div>
        )}

        {loading ? (
          <div className="px-4 py-8 text-center font-mono text-[10px] uppercase tracking-[0.12em] text-bone-500">
            Loading change ledger…
          </div>
        ) : events.length === 0 ? (
          <div className="p-4">
            <EmptyState
              icon="queue"
              title="No change events recorded."
              hint="Post a normalized vendor event to /api/nexus/changes/ingest with the shared webhook secret. Retries are idempotent."
            />
          </div>
        ) : (
          <ul className="divide-y divide-bone-100/[0.06]">
            {events.map((event) => {
              const impact = impacts[event.event_id];
              const open = openId === event.event_id;
              return (
                <li key={event.event_id}>
                  <div className="flex flex-wrap items-start gap-3 px-4 py-3">
                    <div className="w-32 shrink-0 font-mono text-[10px] leading-4 text-bone-400">
                      <div>{fmt(event.occurred_at)}</div>
                      <div className="text-bone-700">seq {event.sequence}</div>
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="neutral">{event.source_system}</Badge>
                        <span className="font-mono text-[11px] text-bone-200">
                          {event.source_object_type} {event.source_record_id}
                        </span>
                        <span className="text-[11px] text-bone-400">{event.change_type}</span>
                        <StatusPill status={event.status} />
                        {event.delivery_id && (
                          <span className="font-mono text-[9px] text-bone-600">delivery {event.delivery_id}</span>
                        )}
                      </div>
                      <div className="mt-1 text-[10px] text-bone-500">
                        received {fmt(event.received_at)}
                        {event.refreshed_at ? ` · impact refreshed ${fmt(event.refreshed_at)}` : ''}
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button type="button" className="btn btn-sm" onClick={() => expand(event)}>
                        {open ? 'Hide' : 'Impact'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => refresh(event)}
                        disabled={busyId === event.event_id}
                      >
                        {busyId === event.event_id ? 'Refreshing…' : 'Recalculate'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() =>
                          onInvestigate(
                            `What is the blast radius of ${event.source_object_type} ${event.source_record_id}?`
                          )
                        }
                      >
                        Investigate
                      </button>
                    </div>
                  </div>

                  {open && (
                    <div className="border-t border-bone-100/[0.06] bg-ink-900/40 px-4 py-3">
                      {!impact ? (
                        <div className="font-mono text-[10px] uppercase tracking-[0.1em] text-bone-500">
                          Calculating deterministic graph impact…
                        </div>
                      ) : (
                        <div className="space-y-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <Badge tone={impact.verified_edges > 0 ? 'good' : 'neutral'}>
                              {impact.verified_edges} verified edges
                            </Badge>
                            <Badge tone={impact.pending_edges > 0 ? 'warn' : 'neutral'}>
                              {impact.pending_edges} pending edges
                            </Badge>
                            <Badge tone="neutral">{impact.affected_nodes.length} affected records</Badge>
                            <Badge tone="neutral">{impact.affected_investigations.length} investigations</Badge>
                          </div>
                          <p className="text-[11px] leading-relaxed text-bone-400">{impact.formula}</p>
                          {impact.affected_nodes.length === 0 ? (
                            <p className="text-[11px] text-bone-500">
                              No recorded relationship touches this record yet. That is a stated gap, not a zero-impact claim.
                            </p>
                          ) : (
                            <ul className="grid gap-1 sm:grid-cols-2">
                              {impact.affected_nodes.map((node) => (
                                <li
                                  key={`${node.system}:${node.object_type}:${node.record_id}`}
                                  className="flex items-center gap-2 rounded-sm border border-bone-100/10 px-2 py-1 font-mono text-[10px] text-bone-300"
                                >
                                  <span className="text-bone-500">{node.system}</span>
                                  <span>{node.object_type}</span>
                                  <span className="text-bone-200">{node.record_id}</span>
                                </li>
                              ))}
                            </ul>
                          )}
                          {impact.affected_investigations.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {impact.affected_investigations.map((id) => (
                                <Badge key={id} tone="neutral">
                                  {id}
                                </Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}
