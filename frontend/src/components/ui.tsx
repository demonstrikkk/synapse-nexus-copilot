import { useEffect, useRef, type ReactNode } from 'react';
import type { Tone } from '../types';
import { Icon, type IconName } from './icons';

const TONE: Record<Tone, string> = {
  neutral: 'border-bone-100/12 bg-bone-100/[0.035] text-bone-300',
  good: 'border-verdigris-500/40 bg-verdigris-500/10 text-verdigris-300',
  warn: 'border-brass-500/40 bg-brass-500/10 text-brass-300',
  bad: 'border-oxblood-500/45 bg-oxblood-500/10 text-oxblood-300',
  info: 'border-bone-100/25 bg-bone-100/[0.06] text-bone-100',
  accent: 'border-brass-500/45 bg-brass-500/10 text-brass-300',
};

export function Badge({
  tone = 'neutral',
  children,
  title,
  icon,
}: {
  tone?: Tone;
  children: ReactNode;
  title?: string;
  icon?: IconName;
}) {
  return (
    <span title={title} className={`chip ${TONE[tone]}`}>
      {icon && <Icon name={icon} size={10} />}
      {children}
    </span>
  );
}

export function statusTone(status: string | undefined | null): Tone {
  const value = (status || '').toUpperCase();
  if (
    ['CONNECTED', 'SUCCEEDED', 'EXECUTED', 'AVAILABLE', 'CURRENT', 'READY', 'VERIFIED', 'OK', 'COMPLETED'].includes(value)
  )
    return 'good';
  if (['PENDING_APPROVAL', 'PENDING', 'NEEDS_CLARIFICATION', 'PARTIAL', 'DEGRADED', 'STALE'].includes(value))
    return 'warn';
  if (
    [
      'UNAVAILABLE',
      'FAILED',
      'BLOCKED',
      'NOT_CONFIGURED',
      'UNCONFIGURED',
      'NOT_INSTALLED',
      'EXPIRED',
      'TAMPERED',
      'REJECTED',
      'INVALID',
      'ERROR',
      'UNKNOWN',
    ].includes(value)
  )
    return 'bad';
  if (['RUNNING', 'STARTED'].includes(value)) return 'info';
  return 'neutral';
}

const LIVE = new Set(['RUNNING', 'STARTED', 'PENDING', 'PENDING_APPROVAL', 'STREAMING']);

export function StatusPill({ status }: { status: string | undefined | null }) {
  const value = (status || 'UNKNOWN').toUpperCase();
  const tone = statusTone(value);
  return (
    <span className={`chip ${TONE[tone]}`}>
      <span className={`dot ${LIVE.has(value) ? 'animate-pulse' : ''}`} aria-hidden="true" />
      {value}
    </span>
  );
}

export function Panel({
  title,
  subtitle,
  actions,
  children,
  className = '',
  flush = false,
  quiet = false,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  flush?: boolean;
  quiet?: boolean;
}) {
  return (
    <section className={`${quiet ? 'panel panel-quiet' : 'panel'} ${className}`}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-4 border-b border-bone-100/10 px-4 py-3">
          <div className="min-w-0">
            {title && <h2 className="text-[13px] font-semibold tracking-[-0.01em] text-bone-50">{title}</h2>}
            {subtitle && <p className="mt-1 max-w-[70ch] text-[11px] leading-relaxed text-bone-400">{subtitle}</p>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={flush ? '' : 'p-4'}>{children}</div>
    </section>
  );
}

export function EmptyState({
  title,
  hint,
  icon,
}: {
  title: string;
  hint?: string;
  icon?: IconName;
}) {
  return (
    <div className="flex flex-col items-center justify-center rounded-sm border border-dashed border-bone-100/12 px-6 py-9 text-center">
      {icon && (
        <span className="mb-2 text-bone-500">
          <Icon name={icon} size={20} />
        </span>
      )}
      <p className="text-xs font-medium text-bone-300">{title}</p>
      {hint && <p className="mx-auto mt-1.5 max-w-sm text-[11px] leading-relaxed text-bone-500">{hint}</p>}
    </div>
  );
}

/** A tick meter, not a progress bar: confidence is read as a measured scale. */
export function Meter({ value, label }: { value: number; label?: string }) {
  const clamped = Math.max(0, Math.min(1, Number.isFinite(value) ? value : 0));
  const ticks = 24;
  const filled = Math.round(clamped * ticks);
  const tone = clamped >= 0.75 ? 'bg-verdigris-400' : clamped >= 0.5 ? 'bg-brass-400' : 'bg-bone-500';
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-[15px] tabular-nums leading-none text-bone-50">{clamped.toFixed(3)}</span>
        {label && <span className="label">{label}</span>}
      </div>
      <div className="mt-2 flex h-2 items-end gap-[3px]" role="img" aria-label={`${label ?? 'value'}: ${clamped.toFixed(3)} of 1`}>
        {Array.from({ length: ticks }).map((_, index) => (
          <span
            key={index}
            className={`w-[2px] rounded-[1px] transition-colors duration-300 ${
              index < filled ? tone : 'bg-bone-100/12'
            }`}
            style={{ height: index < filled ? `${5 + (index % 3)}px` : '4px' }}
          />
        ))}
      </div>
    </div>
  );
}

export function Kpi({
  label,
  value,
  hint,
  tone = 'neutral',
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: Tone;
}) {
  return (
    <div className="panel px-3 py-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="label">{label}</span>
        {hint && <Badge tone={tone}>{hint}</Badge>}
      </div>
      <div className="mt-1.5 font-mono text-[17px] tabular-nums leading-none text-bone-50">{value}</div>
    </div>
  );
}

export function KeyValue({ label, children, mono = false }: { label: string; children: ReactNode; mono?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="label">{label}</dt>
      <dd className={`mt-1 break-words text-[12px] leading-relaxed text-bone-200 ${mono ? 'font-mono text-[11px]' : ''}`}>
        {children}
      </dd>
    </div>
  );
}

export function JsonBlock({ value, maxHeight = '16rem' }: { value: unknown; maxHeight?: string }) {
  return (
    <pre
      className="overflow-auto rounded-sm border border-bone-100/10 bg-ink-950/70 p-3 font-mono text-[11px] leading-[1.65] text-bone-300"
      style={{ maxHeight }}
    >
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return <div className="label label-bright">{children}</div>;
}

export function Stamp({ children, tone = 'brass' }: { children: ReactNode; tone?: 'brass' | 'verdigris' | 'oxblood' }) {
  const color =
    tone === 'verdigris' ? 'text-verdigris-400' : tone === 'oxblood' ? 'text-oxblood-400' : 'text-brass-400';
  return (
    <span className={`seal -rotate-[1.5deg] ${color}`} style={{ backgroundColor: 'transparent' }}>
      {children}
    </span>
  );
}

export function Divider({ className = '' }: { className?: string }) {
  return <hr className={`rule-fade ${className}`} />;
}

/** Enables reveal transitions only when motion is welcome. */
export function useMotionPreference() {
  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    const apply = () => {
      document.documentElement.dataset.motion = query.matches ? 'off' : 'on';
    };
    apply();
    query.addEventListener('change', apply);
    return () => query.removeEventListener('change', apply);
  }, []);
}

/** Reveals its children once, when they first enter the viewport. */
export function Reveal({
  children,
  delay = 0,
  className = '',
  as: Tag = 'div',
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
  as?: 'div' | 'section' | 'li' | 'header' | 'article';
}) {
  const ref = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    if (typeof IntersectionObserver === 'undefined') {
      element.setAttribute('data-shown', '');
      return;
    }

    // Anything already on screen at mount is revealed on the next frame, so a
    // missed observer callback can never leave the first viewport blank.
    const rect = element.getBoundingClientRect();
    if (rect.top < window.innerHeight && rect.bottom > 0) {
      const frame = requestAnimationFrame(() => element.setAttribute('data-shown', ''));
      return () => cancelAnimationFrame(frame);
    }

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            element.setAttribute('data-shown', '');
            observer.disconnect();
          }
        }
      },
      { rootMargin: '0px 0px -48px 0px', threshold: 0.04 }
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  return (
    <Tag
      ref={ref as never}
      data-reveal=""
      className={className}
      style={{ ['--reveal-delay' as string]: `${delay}ms` }}
    >
      {children}
    </Tag>
  );
}

export function Skeleton({ className = '' }: { className?: string }) {
  return (
    <div className={`relative overflow-hidden rounded-sm bg-bone-100/[0.05] ${className}`}>
      <div className="absolute inset-0 animate-sweep bg-gradient-to-r from-transparent via-bone-100/[0.06] to-transparent" />
    </div>
  );
}
