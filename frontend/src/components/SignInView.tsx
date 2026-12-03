import { useEffect, useState } from 'react';
import { api, setAuthToken } from '../api';
import type { Operator, StatusResponse } from '../types';
import { Icon } from './icons';
import { StatusPill } from './ui';

const DEMO_OPERATORS = [
  { username: 'maya.lin', password: 'ops-manager-2026', role: 'operations_manager', can: 'approve issue comments' },
  { username: 'arjun.mehta', password: 'finance-2026', role: 'finance_approver', can: 'approve purchase orders' },
  { username: 'junior.analyst', password: 'analyst-2026', role: 'analyst', can: 'investigate only' },
];

export function SignInView({
  onSignedIn,
  onHome,
}: {
  onSignedIn: (operator: Operator) => void;
  onHome: () => void;
}) {
  const [username, setUsername] = useState('maya.lin');
  const [password, setPassword] = useState('ops-manager-2026');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<StatusResponse | null>(null);

  useEffect(() => {
    api.status().then(setStatus).catch(() => undefined);
  }, []);

  const submit = async (user: string, pass: string) => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.login(user, pass);
      setAuthToken(response.access_token);
      onSignedIn(response.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const systems = [
    { label: 'Dolibarr', value: status?.dolibarr.status },
    { label: 'Gitea', value: status?.gitea.status },
    { label: 'Synapse CLI', value: status?.synapse.status },
    { label: 'Model', value: status?.llm.status },
  ];

  return (
    <div className="relative flex min-h-screen flex-col bg-ink-950">
      <div className="pointer-events-none absolute inset-0 ledger-grid" aria-hidden="true" />

      <header className="relative mx-auto flex h-14 w-full max-w-[920px] items-center px-5 sm:px-0">
        <button type="button" onClick={onHome} className="group flex items-center gap-2.5">
          <span className="flex h-7 w-7 items-center justify-center rounded-sm border border-brass-500/50 bg-brass-500/10 font-mono text-[10px] font-semibold tracking-[0.08em] text-brass-300 transition-colors duration-200 group-hover:border-brass-400 group-hover:text-brass-200">
            SN
          </span>
          <span className="text-[13px] font-semibold tracking-[-0.01em] text-bone-50">Synapse Nexus</span>
        </button>
        <button
          type="button"
          onClick={onHome}
          className="ml-auto flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-bone-500 transition-colors duration-150 hover:text-bone-200"
        >
          <Icon name="arrowRight" size={12} className="rotate-180" />
          Back to site
        </button>
      </header>

      <main className="relative flex flex-1 items-center justify-center px-5 py-10 sm:px-8">
        <div className="grid w-full max-w-[920px] overflow-hidden rounded-sm border border-bone-100/12 bg-ink-850 shadow-[0_18px_60px_-24px_rgba(0,0,0,0.85)] lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
          {/* Left: what you are signing into, and its real state. */}
          <div className="hidden flex-col justify-between border-r border-bone-100/10 bg-ink-900/70 p-7 lg:flex">
            <div>
              <h1 className="text-balance text-[26px] font-bold leading-[1.1] tracking-[-0.028em] text-bone-50">
                Operations console
              </h1>
              <p className="mt-3 max-w-[34ch] text-[12px] leading-relaxed text-bone-400">
                Investigations, evidence and approvals across Dolibarr and Gitea. Every action is attributed and
                every mutation is verified after the fact.
              </p>
            </div>

            <div className="mt-8">
              <div className="label">Control-plane state</div>
              <ul className="mt-2.5 space-y-2">
                {systems.map((system) => (
                  <li key={system.label} className="flex items-center gap-2">
                    <span className="w-[76px] shrink-0 text-[11px] text-bone-400">{system.label}</span>
                    <StatusPill status={system.value} />
                  </li>
                ))}
              </ul>
              <p className="mt-4 flex items-start gap-1.5 text-[10px] leading-relaxed text-bone-500">
                <Icon name="shield" size={12} className="mt-[1px] shrink-0" />
                Reported live by the control plane. Nothing here is a placeholder.
              </p>
            </div>
          </div>

          {/* Right: the form. */}
          <div className="p-6 sm:p-7">
            <div className="lg:hidden">
              <h1 className="text-[22px] font-bold leading-tight tracking-[-0.026em] text-bone-50">
                Operations console
              </h1>
              <p className="mt-1.5 text-[12px] leading-relaxed text-bone-400">
                Investigations, evidence and approvals across Dolibarr and Gitea.
              </p>
            </div>

            <form
              onSubmit={(event) => {
                event.preventDefault();
                submit(username, password);
              }}
              className="mt-5 space-y-3.5 lg:mt-0"
            >
              <div>
                <label htmlFor="username" className="label">
                  Operator
                </label>
                <input
                  id="username"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  autoComplete="username"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="field mt-1.5 font-mono text-[12px]"
                />
              </div>
              <div>
                <label htmlFor="password" className="label">
                  Password
                </label>
                <input
                  id="password"
                  type="password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  autoComplete="current-password"
                  className="field mt-1.5 font-mono text-[12px]"
                />
              </div>

              {error && (
                <p
                  role="alert"
                  className="flex items-start gap-1.5 rounded-sm border border-oxblood-500/40 bg-oxblood-500/10 px-2.5 py-1.5 text-[11px] leading-relaxed text-oxblood-300"
                >
                  <Icon name="alert" size={12} className="mt-[2px] shrink-0" />
                  {error}
                </p>
              )}

              <button type="submit" disabled={busy} className="btn btn-solid w-full py-2 text-[12px]">
                {busy ? 'Signing in…' : 'Sign in'}
                {!busy && <Icon name="arrowRight" size={13} />}
              </button>
            </form>

            <div className="mt-6 border-t border-bone-100/10 pt-4">
              <div className="flex items-baseline justify-between">
                <span className="label">Seeded demo operators</span>
                <span className="font-mono text-[9px] uppercase tracking-[0.1em] text-bone-500">demo only</span>
              </div>
              <div className="mt-2 space-y-1">
                {DEMO_OPERATORS.map((operator) => (
                  <button
                    key={operator.username}
                    type="button"
                    onClick={() => {
                      setUsername(operator.username);
                      setPassword(operator.password);
                      submit(operator.username, operator.password);
                    }}
                    disabled={busy}
                    className="group flex w-full items-center gap-2 rounded-sm border border-transparent px-2 py-1.5 text-left transition-colors duration-150 hover:border-bone-100/12 hover:bg-bone-100/[0.04] disabled:opacity-40"
                  >
                    <span className="font-mono text-[11px] text-bone-200">{operator.username}</span>
                    <span className="font-mono text-[9px] uppercase tracking-[0.08em] text-bone-500">
                      {operator.role}
                    </span>
                    <span className="ml-auto hidden text-[10px] text-bone-500 sm:block">{operator.can}</span>
                    <Icon
                      name="arrowRight"
                      size={11}
                      className="shrink-0 text-bone-700 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-bone-400"
                    />
                  </button>
                ))}
              </div>
              <p className="mt-3 text-[10px] leading-relaxed text-bone-500">
                Roles are enforced by the backend. An analyst can investigate but cannot approve a mutation.
              </p>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
