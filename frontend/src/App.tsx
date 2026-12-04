import { useCallback, useEffect, useRef, useState } from 'react';
import { api, getAuthToken, setAuthToken } from './api';
import { ApprovalsView, ExecutionsView } from './components/GovernanceViews';
import { HomeView } from './components/HomeView';
import { Icon, type IconName } from './components/icons';
import { CustomerView, ExceptionsView, IntegrationsView, ObservabilityView } from './components/PlatformViews';
import { ChangeTimelineView } from './components/ChangeTimelineView';
import { NotificationsMenu } from './components/NotificationsMenu';
import { RelationshipExplorerView } from './components/RelationshipExplorerView';
import { CouncilView } from './components/CouncilView';
import { SignInView } from './components/SignInView';
import { WorkbenchView } from './components/WorkbenchView';
import { Badge, StatusPill, useMotionPreference } from './components/ui';
import type {
  Approval,
  Execution,
  ExceptionItem,
  IntegrationsResponse,
  Observability,
  Operator,
  StatusResponse,
} from './types';

type NavId =
  | 'workbench'
  | 'council'
  | 'timeline'
  | 'relationships'
  | 'approvals'
  | 'executions'
  | 'customers'
  | 'exceptions'
  | 'integrations'
  | 'observability';

type WorkspaceId = 'investigate' | 'signals' | 'governance' | 'integrations' | 'observability';

const WORKSPACES: {
  id: WorkspaceId;
  label: string;
  group: string;
  icon: IconName;
  defaultNav: NavId;
  tabs: { id: NavId; label: string }[];
}[] = [
  {
    id: 'investigate',
    label: 'Investigate',
    group: 'Operations',
    icon: 'investigate',
    defaultNav: 'workbench',
    tabs: [
      { id: 'workbench', label: 'Workbench' },
      { id: 'council', label: 'Council' },
      { id: 'customers', label: 'Customer 360' },
    ],
  },
  {
    id: 'signals',
    label: 'Signals',
    group: 'Operations',
    icon: 'queue',
    defaultNav: 'exceptions',
    tabs: [
      { id: 'exceptions', label: 'Exception queue' },
      { id: 'timeline', label: 'Change timeline' },
      { id: 'relationships', label: 'Relationships' },
    ],
  },
  {
    id: 'governance',
    label: 'Governance',
    group: 'Operations',
    icon: 'seal',
    defaultNav: 'approvals',
    tabs: [
      { id: 'approvals', label: 'Approvals' },
      { id: 'executions', label: 'Executions & receipts' },
    ],
  },
  {
    id: 'integrations',
    label: 'Integrations',
    group: 'Platform',
    icon: 'integrations',
    defaultNav: 'integrations',
    tabs: [],
  },
  {
    id: 'observability',
    label: 'Observability',
    group: 'Platform',
    icon: 'observability',
    defaultNav: 'observability',
    tabs: [],
  },
];

function workspaceFor(nav: NavId) {
  return WORKSPACES.find((w) => w.defaultNav === nav || w.tabs.some((t) => t.id === nav)) ?? WORKSPACES[0];
}

function HealthChip({ label, status }: { label: string; status: string | undefined }) {
  const tone =
    status === 'CONNECTED' || status === 'AVAILABLE' || status === 'CONFIGURED'
      ? 'text-verdigris-400'
      : status === undefined
        ? 'text-bone-500'
        : 'text-oxblood-400';
  return (
    <span className="inline-flex items-center gap-1.5" title={`${label}: ${status ?? 'unknown'}`}>
      <span className={`dot ${status === 'RUNNING' ? 'animate-pulse' : ''}`} style={{ color: 'currentColor' }} />
      <span className="font-mono text-[10px] uppercase tracking-[0.1em] text-bone-500">{label}</span>
      <span className={`font-mono text-[10px] uppercase tracking-[0.06em] ${tone}`}>
        {status ?? 'UNKNOWN'}
      </span>
    </span>
  );
}

function NavList({
  nav,
  setNav,
  pending,
  exceptions,
}: {
  nav: NavId;
  setNav: (id: NavId) => void;
  pending: number;
  exceptions: number;
}) {
  const activeWorkspace = workspaceFor(nav);
  const groups = Array.from(new Set(WORKSPACES.map((item) => item.group)));
  return (
    <nav className="flex-1 space-y-5 overflow-y-auto px-2.5 py-4" aria-label="Console sections">
      {groups.map((group) => (
        <div key={group} className="space-y-0.5">
          <div className="px-2 pb-1.5 font-mono text-[9px] uppercase tracking-[0.18em] text-bone-500">{group}</div>
          {WORKSPACES.filter((item) => item.group === group).map((item) => {
            const isActive = activeWorkspace.id === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setNav(item.defaultNav)}
                aria-current={isActive ? 'page' : undefined}
                className="nav-item"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Icon
                    name={item.icon}
                    size={14}
                    className={isActive ? 'shrink-0 text-brass-400' : 'shrink-0 text-bone-500'}
                  />
                  <span className="truncate">{item.label}</span>
                </span>
                {item.id === 'governance' && pending > 0 && <Badge tone="warn">{pending}</Badge>}
                {item.id === 'signals' && exceptions > 0 && <Badge tone="neutral">{exceptions}</Badge>}
              </button>
            );
          })}
        </div>
      ))}
    </nav>
  );
}

export default function App() {
  useMotionPreference();

  const [path, setPath] = useState(() => window.location.pathname.replace(/\/+$/, '') || '/');
  const [operator, setOperator] = useState<Operator | null>(null);
  const [nav, setNav] = useState<NavId>('workbench');
  const [seed, setSeed] = useState<{ text: string; nonce: number }>({ text: '', nonce: 0 });
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [receipts, setReceipts] = useState<Record<string, unknown>[]>([]);
  const [exceptions, setExceptions] = useState<ExceptionItem[]>([]);
  const [exceptionNotes, setExceptionNotes] = useState<string[]>([]);
  const [integrations, setIntegrations] = useState<IntegrationsResponse | null>(null);
  const [observability, setObservability] = useState<Observability | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [syncedAt, setSyncedAt] = useState<string | null>(null);
  const [mobileNav, setMobileNav] = useState(false);
  const [booted, setBooted] = useState(false);
  const drawerRef = useRef<HTMLDivElement | null>(null);

  const navigate = useCallback((to: string) => {
    if (window.location.pathname !== to) window.history.pushState({}, '', to);
    setPath(to.replace(/\/+$/, '') || '/');
    setMobileNav(false);
    window.scrollTo({ top: 0 });
  }, []);

  useEffect(() => {
    const onPop = () => setPath(window.location.pathname.replace(/\/+$/, '') || '/');
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  const loadCore = useCallback(async () => {
    try {
      const [statusResponse, approvalsResponse, executionsResponse, exceptionResponse] = await Promise.all([
        api.status(),
        api.listApprovals(),
        api.listExecutions(),
        api.exceptions(),
      ]);
      setStatus(statusResponse);
      setApprovals(approvalsResponse.approvals);
      setExecutions(executionsResponse.executions);
      setReceipts(executionsResponse.receipts);
      setExceptions(exceptionResponse.exceptions);
      setExceptionNotes(exceptionResponse.notes ?? []);
      setSyncedAt(new Date().toLocaleTimeString([], { hour12: false }));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    const token = getAuthToken();
    const stored = sessionStorage.getItem('nexus.operator');
    if (token && stored) {
      try {
        setOperator(JSON.parse(stored) as Operator);
      } catch {
        setAuthToken(null);
      }
    }
    setBooted(true);
  }, []);

  useEffect(() => {
    if (!operator) return;
    loadCore();
  }, [operator, loadCore]);

  useEffect(() => {
    if (!operator) return;
    if (nav === 'integrations') api.integrations().then(setIntegrations).catch((err) => setError(String(err)));
    if (nav === 'observability') api.observability().then(setObservability).catch((err) => setError(String(err)));
    if (nav === 'approvals' || nav === 'executions' || nav === 'exceptions') loadCore();
  }, [nav, operator, loadCore]);

  useEffect(() => {
    if (!mobileNav) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileNav(false);
    };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [mobileNav]);

  if (path === '/') {
    return <HomeView onEnter={() => navigate('/console')} />;
  }

  if (!operator) {
    if (!booted) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-ink-950">
          <span className="label">Loading console…</span>
        </div>
      );
    }
    return (
      <SignInView
        onHome={() => navigate('/')}
        onSignedIn={(signedIn) => {
          sessionStorage.setItem('nexus.operator', JSON.stringify(signedIn));
          setOperator(signedIn);
          navigate('/console');
        }}
      />
    );
  }

  const pending = approvals.filter((approval) => approval.status === 'PENDING_APPROVAL').length;
  const activeWorkspace = workspaceFor(nav);
  const activeLabel = activeWorkspace.label;
  const activeGroup = activeWorkspace.group;

  const signOut = () => {
    setAuthToken(null);
    sessionStorage.removeItem('nexus.operator');
    setOperator(null);
    setStatus(null);
    setApprovals([]);
    setExecutions([]);
    navigate('/');
  };

  const investigate = (text: string) => {
    setSeed({ text, nonce: Date.now() });
    setNav('workbench');
    setMobileNav(false);
  };

  const sidebar = (
    <div className="flex h-full flex-col bg-ink-900">
      <div className="flex h-14 shrink-0 items-center gap-2.5 border-b border-bone-100/10 px-3.5">
        <button
          type="button"
          onClick={() => navigate('/')}
          className="group flex min-w-0 items-center gap-2.5 text-left"
          title="Back to the site"
        >
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm border border-brass-500/50 bg-brass-500/10 font-mono text-[10px] font-semibold tracking-[0.08em] text-brass-300 transition-colors duration-200 group-hover:border-brass-400 group-hover:text-brass-200">
            SN
          </span>
          <span className="min-w-0 leading-none">
            <span className="block truncate text-[12px] font-semibold tracking-[-0.01em] text-bone-50">
              Synapse Nexus
            </span>
            <span className="mt-0.5 block truncate font-mono text-[9px] uppercase tracking-[0.16em] text-bone-500">
              {status?.mode ?? 'live'} console
            </span>
          </span>
        </button>
      </div>

      <NavList
        nav={nav}
        setNav={(id) => {
          setNav(id);
          setMobileNav(false);
        }}
        pending={pending}
        exceptions={exceptions.length}
      />

      {pending > 0 && (
        <button
          type="button"
          onClick={() => setNav('approvals')}
          className="mx-2.5 mb-3 flex items-center gap-2 rounded-sm border border-brass-500/30 bg-brass-500/[0.07] px-2.5 py-2 text-left transition-colors duration-150 hover:bg-brass-500/[0.12]"
        >
          <span className="text-brass-400">
            <Icon name="seal" size={14} />
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-[11px] font-medium text-brass-200">
              {pending} awaiting signature
            </span>
            <span className="block font-mono text-[9px] uppercase tracking-[0.1em] text-bone-500">
              review before expiry
            </span>
          </span>
          <Icon name="arrowRight" size={12} className="text-brass-500" />
        </button>
      )}

      <div className="border-t border-bone-100/10 p-2.5">
        <div className="flex items-center gap-2 px-1">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-sm border border-bone-100/15 bg-bone-100/[0.05] font-mono text-[10px] uppercase text-bone-300">
            {operator.username.slice(0, 2)}
          </span>
          <span className="min-w-0 flex-1 leading-tight">
            <span className="block truncate font-mono text-[11px] text-bone-200">{operator.username}</span>
            <span className="block truncate font-mono text-[9px] uppercase tracking-[0.08em] text-bone-500">
              {operator.role}
            </span>
          </span>
          <button
            type="button"
            onClick={signOut}
            className="rounded-sm p-1.5 text-bone-500 transition-colors duration-150 hover:bg-bone-100/[0.06] hover:text-bone-200"
            title="Sign out"
            aria-label="Sign out"
          >
            <Icon name="power" size={14} />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-ink-950 text-bone-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-sm focus:border focus:border-brass-400 focus:bg-ink-900 focus:px-3 focus:py-1.5 focus:font-mono focus:text-[11px] focus:text-brass-200"
      >
        Skip to console content
      </a>
      <aside className="sticky top-0 hidden h-screen w-[228px] shrink-0 border-r border-bone-100/10 lg:block">
        {sidebar}
      </aside>

      {mobileNav && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <button
            type="button"
            aria-label="Close navigation"
            className="absolute inset-0 bg-ink-950/70 backdrop-blur-[2px]"
            onClick={() => setMobileNav(false)}
          />
          <div
            ref={drawerRef}
            className="absolute inset-y-0 left-0 w-[248px] border-r border-bone-100/12 shadow-[18px_0_48px_-24px_rgba(0,0,0,0.9)]"
            style={{ animation: 'drawer-in 260ms cubic-bezier(0.32,0.72,0,1) both' }}
          >
            {sidebar}
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-3 border-b border-bone-100/10 bg-ink-950/85 px-3 backdrop-blur-md sm:px-5">
          <button
            type="button"
            onClick={() => setMobileNav(true)}
            className="rounded-sm p-1.5 text-bone-400 transition-colors duration-150 hover:bg-bone-100/[0.06] hover:text-bone-100 lg:hidden"
            aria-label="Open navigation"
          >
            <Icon name="menu" size={17} />
          </button>

          <div className="flex shrink-0 items-baseline gap-2">
            <span className="whitespace-nowrap text-[13px] font-semibold tracking-[-0.01em] text-bone-50">{activeLabel}</span>
            <span className="hidden font-mono text-[9px] uppercase tracking-[0.16em] text-bone-500 xl:inline">
              {activeGroup}
            </span>
          </div>

          <div className="ml-auto flex min-w-0 items-center gap-2.5 sm:gap-3">
            <div className="hidden items-center gap-2.5 xl:flex">
              <HealthChip label="Dolibarr" status={status?.dolibarr.status} />
              <span className="h-3 w-px bg-bone-100/12" aria-hidden="true" />
              <HealthChip label="Gitea" status={status?.gitea.status} />
              <span className="h-3 w-px bg-bone-100/12" aria-hidden="true" />
              <HealthChip label="Synapse" status={status?.synapse.status} />
              <span className="h-3 w-px bg-bone-100/12" aria-hidden="true" />
              <HealthChip label="Model" status={status?.llm.status} />
            </div>
            <span className="hidden font-mono text-[9px] uppercase tracking-[0.1em] text-bone-700 xl:inline">
              {syncedAt ? `synced ${syncedAt}` : ''}
            </span>
            <NotificationsMenu
              pendingApprovals={pending}
              exceptionCount={exceptions.length}
              onNavigate={(target) => setNav(target as NavId)}
            />
            <button
              type="button"
              onClick={loadCore}
              className="rounded-sm border border-bone-100/12 p-1.5 text-bone-400 transition-colors duration-150 hover:border-bone-100/25 hover:text-bone-100"
              title="Refresh control-plane state"
              aria-label="Refresh control-plane state"
            >
              <Icon name="refresh" size={14} />
            </button>
          </div>
        </header>

        {error && (
          <div
            role="alert"
            className="flex items-center justify-between gap-3 border-b border-oxblood-500/30 bg-oxblood-500/[0.08] px-4 py-1.5"
          >
            <span className="flex min-w-0 items-start gap-2 font-mono text-[10px] leading-relaxed text-oxblood-300">
              <Icon name="alert" size={12} className="mt-[1px] shrink-0" />
              <span className="break-words">{error}</span>
            </span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="shrink-0 font-mono text-[10px] uppercase tracking-[0.1em] text-oxblood-400 transition-colors hover:text-oxblood-300"
            >
              dismiss
            </button>
          </div>
        )}

        <main id="main-content" className="min-w-0 flex-1 px-3 py-4 sm:px-5 sm:py-5">
          <div className="mx-auto w-full max-w-[1440px]">
            {activeWorkspace.tabs.length > 0 && (
              <div
                role="tablist"
                aria-label={`${activeWorkspace.label} views`}
                className="mb-4 flex flex-wrap items-center gap-1 border-b border-bone-100/10 pb-2.5"
              >
                {activeWorkspace.tabs.map((tab) => {
                  const selected = nav === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      role="tab"
                      aria-selected={selected}
                      onClick={() => setNav(tab.id)}
                      className={`rounded-sm border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                        selected
                          ? 'border-brass-400/50 bg-brass-500/10 text-brass-200'
                          : 'border-transparent text-bone-400 hover:border-bone-100/10 hover:text-bone-200'
                      }`}
                    >
                      <span>{tab.label}</span>
                      {tab.id === 'approvals' && pending > 0 && (
                        <span className="ml-1.5 font-mono text-[10px] text-brass-400">({pending})</span>
                      )}
                      {tab.id === 'exceptions' && exceptions.length > 0 && (
                        <span className="ml-1.5 font-mono text-[10px] text-bone-400">({exceptions.length})</span>
                      )}
                    </button>
                  );
                })}
              </div>
            )}
            {nav === 'workbench' && <WorkbenchView status={status} seed={seed} onApprovalsChanged={loadCore} />}
            {nav === 'council' && <CouncilView operator={operator} />}
            {nav === 'timeline' && <ChangeTimelineView onInvestigate={investigate} />}
            {nav === 'relationships' && <RelationshipExplorerView onInvestigate={investigate} />}
            {nav === 'exceptions' && (
              <ExceptionsView items={exceptions} notes={exceptionNotes} onInvestigate={investigate} />
            )}
            {nav === 'approvals' && <ApprovalsView approvals={approvals} operator={operator} onRefresh={loadCore} />}
            {nav === 'executions' && <ExecutionsView executions={executions} receipts={receipts} />}
            {nav === 'customers' && <CustomerView onInvestigate={investigate} />}
            {nav === 'integrations' && (
              <IntegrationsView
                data={integrations}
                operator={operator}
                onRefresh={() => api.integrations().then(setIntegrations)}
              />
            )}
            {nav === 'observability' && <ObservabilityView data={observability} />}
          </div>
        </main>
      </div>

      <style>{`@keyframes drawer-in { from { transform: translateX(-100%); } to { transform: none; } }`}</style>
    </div>
  );
}
