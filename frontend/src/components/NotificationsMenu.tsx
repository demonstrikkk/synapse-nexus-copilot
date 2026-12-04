import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { Icon } from './icons';

type Tone = 'warn' | 'bad' | 'neutral';

interface NotificationItem {
  id: string;
  title: string;
  detail: string;
  target: string;
  tone: Tone;
  icon: 'seal' | 'alert' | 'integrations' | 'link';
}

const TONE_CLASS: Record<Tone, string> = {
  warn: 'text-brass-300',
  bad: 'text-oxblood-300',
  neutral: 'text-bone-300',
};

/**
 * Actionable notification centre. It reports only work the control plane can
 * actually prove: approvals waiting for a signature, open exceptions,
 * capabilities that were discovered but not reviewed, and relationship edges
 * that are still unverified. Nothing here is synthesized for atmosphere.
 */
export function NotificationsMenu({
  pendingApprovals,
  exceptionCount,
  onNavigate,
}: {
  pendingApprovals: number;
  exceptionCount: number;
  onNavigate: (target: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pendingReview, setPendingReview] = useState<number | null>(null);
  const [pendingLinks, setPendingLinks] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [registry, links] = await Promise.all([
        api.capabilityRegistry(),
        api.relationships('PENDING'),
      ]);
      setPendingReview(registry.capabilities.filter((row) => row.review_status !== 'APPROVED').length);
      setPendingLinks(links.summary.pending);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    const onPointer = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onPointer);
    };
  }, [open]);

  const items: NotificationItem[] = [];
  if (pendingApprovals > 0) {
    items.push({
      id: 'approvals',
      title: `${pendingApprovals} approval${pendingApprovals === 1 ? '' : 's'} awaiting signature`,
      detail: 'Review the proposed mutation before it expires.',
      target: 'approvals',
      tone: 'warn',
      icon: 'seal',
    });
  }
  if (exceptionCount > 0) {
    items.push({
      id: 'exceptions',
      title: `${exceptionCount} open exception${exceptionCount === 1 ? '' : 's'}`,
      detail: 'Unresolved records reported by the integrations.',
      target: 'exceptions',
      tone: 'bad',
      icon: 'alert',
    });
  }
  if ((pendingReview ?? 0) > 0) {
    items.push({
      id: 'capabilities',
      title: `${pendingReview} capabilit${pendingReview === 1 ? 'y' : 'ies'} awaiting review`,
      detail: 'Discovered tools stay disabled until an operator enables them.',
      target: 'integrations',
      tone: 'warn',
      icon: 'integrations',
    });
  }
  if ((pendingLinks ?? 0) > 0) {
    items.push({
      id: 'relationships',
      title: `${pendingLinks} unverified relationship${pendingLinks === 1 ? '' : 's'}`,
      detail: 'Candidates that are not yet safe to count as evidence.',
      target: 'relationships',
      tone: 'neutral',
      icon: 'link',
    });
  }

  const count =
    pendingApprovals +
    exceptionCount +
    (pendingReview ?? 0) +
    (pendingLinks ?? 0);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => {
          setOpen((value) => !value);
          if (!open) load();
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls="nexus-notifications"
        aria-label={count > 0 ? `${count} notifications` : 'Notifications'}
        className="relative rounded-sm border border-bone-100/12 p-1.5 text-bone-400 transition-colors duration-150 hover:border-bone-100/25 hover:text-bone-100"
      >
        <Icon name="bell" size={14} />
        {count > 0 && (
          <span className="absolute -right-1.5 -top-1.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-brass-500 px-1 font-mono text-[9px] font-semibold leading-none text-ink-950">
            {count > 99 ? '99+' : count}
          </span>
        )}
      </button>

      {open && (
        <div
          id="nexus-notifications"
          role="menu"
          aria-label="Notifications"
          className="absolute right-0 top-[calc(100%+0.5rem)] z-40 w-[min(20rem,calc(100vw-1.5rem))] overflow-hidden rounded-sm border border-bone-100/15 bg-ink-850 shadow-[0_18px_50px_-18px_rgba(0,0,0,0.9)]"
        >
          <div className="flex items-center justify-between border-b border-bone-100/10 px-3 py-2">
            <span className="label">Needs attention</span>
            <button
              type="button"
              onClick={load}
              disabled={loading}
              className="flex items-center gap-1 font-mono text-[9px] uppercase tracking-[0.1em] text-bone-500 transition-colors hover:text-bone-200 disabled:opacity-40"
            >
              <Icon name="refresh" size={10} />
              {loading ? 'checking' : 'recheck'}
            </button>
          </div>

          {error ? (
            <p role="alert" className="px-3 py-3 text-[11px] leading-relaxed text-oxblood-300">
              {error}
            </p>
          ) : items.length === 0 ? (
            <p className="px-3 py-4 text-[11px] leading-relaxed text-bone-500">
              {loading ? 'Checking the control plane…' : 'Nothing needs attention right now.'}
            </p>
          ) : (
            <ul className="divide-y divide-bone-100/[0.06]">
              {items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setOpen(false);
                      onNavigate(item.target);
                    }}
                    className="flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition-colors duration-150 hover:bg-bone-100/[0.04]"
                  >
                    <span className={`mt-0.5 shrink-0 ${TONE_CLASS[item.tone]}`}>
                      <Icon name={item.icon} size={13} />
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[11px] font-medium leading-snug text-bone-200">{item.title}</span>
                      <span className="mt-0.5 block text-[10px] leading-relaxed text-bone-500">{item.detail}</span>
                    </span>
                    <Icon name="arrowRight" size={11} className="ml-auto mt-1 shrink-0 text-bone-700" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
