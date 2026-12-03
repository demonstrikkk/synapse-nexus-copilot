import { useEffect, useRef, useState } from 'react';
import { Badge, Divider, Reveal, Stamp, StatusPill } from './ui';
import { Icon } from './icons';

/**
 * The landing surface for Synapse Nexus.
 *
 * THESIS      A cross-system copilot that proves its work. The page is the case
 *             file of one decision — question, evidence, signature, receipt —
 *             rendered in the instrument's own materials. It refuses the
 *             feature-grid landing page and the neon-glow AI hero.
 * OWN-WORLD   Night-shift dispatch instrumentation crossed with a chain-of-
 *             custody docket: green-black felt, warm bone ink, brass hairlines,
 *             verdigris for what was verified, oxblood for what was refused.
 *             Archivo + JetBrains Mono. 2px radii, machined edges, ruled paper.
 * STORY       The visitor understands that Nexus joins two independent systems,
 *             shows the evidence behind every claim, and cannot change anything
 *             without a signed human approval it then re-verifies.
 * FIRST VIEW  Left 58%: the offer in one headline and one paragraph, the primary
 *             action, and a single mono register line of real build facts.
 *             Right 42%: a live docket assembling itself — question, three
 *             evidence rows, a derived finding, a pending seal.
 * FORM        Case file / docket, position 4 of 7 grounded directions.
 * FINISH      unreviewed and undocumented is unfinished; this build ends with
 *             the finish review, the verdict, and DESIGN.md
 */

const OPERATORS = [
  { username: 'maya.lin', role: 'operations_manager' },
  { username: 'arjun.mehta', role: 'finance_approver' },
  { username: 'junior.analyst', role: 'analyst' },
];

function Wordmark({ onEnter }: { onEnter: () => void }) {
  return (
    <a
      href="/"
      onClick={(event) => {
        event.preventDefault();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }}
      className="group flex items-center gap-2.5"
    >
      <span className="flex h-7 w-7 items-center justify-center rounded-sm border border-brass-500/50 bg-brass-500/10 font-mono text-[10px] font-semibold tracking-[0.08em] text-brass-300 transition-colors duration-200 group-hover:border-brass-400 group-hover:text-brass-200">
        SN
      </span>
      <span className="leading-none">
        <span className="block text-[13px] font-semibold tracking-[-0.01em] text-bone-50">Synapse Nexus</span>
        <span className="mt-0.5 block font-mono text-[9px] uppercase tracking-[0.18em] text-bone-500">
          Operations console
        </span>
      </span>
      <span className="sr-only">Home</span>
    </a>
  );
}

function TopBar({ onEnter }: { onEnter: () => void }) {
  const [lifted, setLifted] = useState(false);

  useEffect(() => {
    const onScroll = () => setLifted(window.scrollY > 12);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  return (
    <header
      className={`sticky top-0 z-40 transition-[background-color,border-color,backdrop-filter] duration-300 ${
        lifted ? 'border-b border-bone-100/10 bg-ink-950/85 backdrop-blur-md' : 'border-b border-transparent'
      }`}
    >
      <div className="mx-auto flex h-14 w-full max-w-[1180px] items-center gap-6 px-5 sm:px-8">
        <Wordmark onEnter={onEnter} />
        <nav className="ml-auto hidden items-center gap-6 md:flex" aria-label="Sections">
          <a href="#join" className="link-underline font-mono text-[10px] uppercase tracking-[0.16em] text-bone-400">
            The join
          </a>
          <a href="#boundary" className="link-underline font-mono text-[10px] uppercase tracking-[0.16em] text-bone-400">
            The boundary
          </a>
          <a href="#receipt" className="link-underline font-mono text-[10px] uppercase tracking-[0.16em] text-bone-400">
            The receipt
          </a>
        </nav>
        <button type="button" onClick={onEnter} className="btn btn-primary btn-sm ml-auto md:ml-0">
          Open console
          <Icon name="arrowRight" size={13} />
        </button>
      </div>
    </header>
  );
}

/* ------------------------------------------------------------------ docket */

type EvidenceRow = { system: string; record: string; kind: string; note: string };

function EvidenceLine({ row, index }: { row: EvidenceRow; index: number }) {
  return (
    <div className="strike-row flex items-start gap-2.5 py-1.5" style={{ ['--row-index' as string]: index }}>
      <span className="mt-[3px] w-[52px] shrink-0 font-mono text-[9px] uppercase tracking-[0.12em] text-bone-500">
        {row.system}
      </span>
      <span className="mt-[3px] h-1 w-1 shrink-0 rounded-full bg-brass-500/70" aria-hidden="true" />
      <span className="min-w-0 flex-1">
        <span className="block truncate font-mono text-[11px] leading-tight text-bone-100">{row.record}</span>
        <span className="mt-0.5 block truncate text-[10px] leading-tight text-bone-500">{row.note}</span>
      </span>
      <span className="mt-[3px] shrink-0 font-mono text-[9px] uppercase tracking-[0.08em] text-verdigris-500">
        {row.kind}
      </span>
    </div>
  );
}

function HeroDocket() {
  const rows: EvidenceRow[] = [
    { system: 'Dolibarr', record: 'SO2612-0001', kind: 'current', note: 'sales order · Apex Components' },
    { system: 'Dolibarr', record: 'SKU-ROTOR-01', kind: 'current', note: '12 on hand · reorder level 50' },
    { system: 'Gitea', record: 'Issue #1', kind: 'current', note: 'priority/high · cust:CU-APEX-001' },
  ];

  return (
    <div className="docket grain relative overflow-hidden">
      <div className="flex items-center gap-2 border-b border-bone-100/10 px-4 py-2.5">
        <span className="label">Investigation</span>
        <span className="font-mono text-[10px] text-bone-500">INV-7C41</span>
        <span className="ml-auto">
          <StatusPill status="COMPLETED" />
        </span>
      </div>

      <div className="px-4 pt-3.5">
        <p className="text-[13px] leading-[1.55] text-bone-100">
          Why is the Apex Components order delayed, and is there an open support issue?
        </p>
      </div>

      <div className="mt-3 border-t border-bone-100/10 px-4 py-1">
        {rows.map((row, index) => (
          <EvidenceLine key={row.record} row={row} index={index} />
        ))}
      </div>

      <div className="strike-row border-t border-bone-100/10 px-4 py-2.5" style={{ ['--row-index' as string]: 3 }}>
        <div className="flex items-center gap-2">
          <Badge tone="info">derived</Badge>
          <span className="font-mono text-[9px] uppercase tracking-[0.12em] text-bone-500">finding</span>
        </div>
        <p className="mt-1.5 text-[11px] leading-relaxed text-bone-300">
          The order is validated but undelivered, and SKU-ROTOR-01 is 38 units below its reorder level.
        </p>
      </div>

      <div
        className="strike-row border-t border-bone-100/10 bg-brass-500/[0.05] px-4 py-2.5"
        style={{ ['--row-index' as string]: 4 }}
      >
        <div className="flex items-center gap-2">
          <Badge tone="accent" icon="seal">
            proposed
          </Badge>
          <span className="font-mono text-[10px] text-bone-300">gitea.comment_issue</span>
          <span className="ml-auto font-mono text-[10px] text-bone-500">#1</span>
        </div>
        <p className="mt-1.5 text-[11px] leading-relaxed text-bone-400">
          Add one evidence-cited comment to the issue. Requires an operations manager.
        </p>
      </div>

      <div className="flex items-center gap-2 border-t border-bone-100/10 px-4 py-2">
        <span className="font-mono text-[9px] uppercase tracking-[0.14em] text-bone-500">sig</span>
        <span className="truncate font-mono text-[9px] text-bone-500">9f2c41d0…a41d</span>
        <span className="seal-stamp ml-auto shrink-0 text-brass-400">
          <span className="seal">pending</span>
        </span>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------- hero */

function Hero({ onEnter }: { onEnter: () => void }) {
  return (
    <section className="relative overflow-hidden">
      <div className="pointer-events-none absolute inset-0 ledger-grid" aria-hidden="true" />
      <div
        className="pointer-events-none absolute inset-x-0 top-0 h-[420px]"
        style={{
          background:
            'radial-gradient(ellipse 70% 100% at 22% 0%, rgba(210,168,95,0.07) 0%, transparent 62%)',
        }}
        aria-hidden="true"
      />

      <div className="relative mx-auto grid w-full max-w-[1180px] gap-12 px-5 pb-16 pt-12 sm:px-8 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)] lg:gap-14 lg:pb-24 lg:pt-20">
        <div className="min-w-0">
          <h1 className="max-w-[15ch] text-balance text-[clamp(2.35rem,5.2vw,4.15rem)] font-bold leading-[0.98] tracking-[-0.035em] text-bone-50">
            Reads Dolibarr and Gitea together.
            <span className="mt-2 block text-bone-300">Changes nothing without a signature.</span>
          </h1>

          <p className="mt-6 max-w-measure text-pretty text-[14px] leading-[1.72] text-bone-300 sm:text-[15px]">
            Nexus investigates across both systems, cites every record it used, and routes any change through a
            named approver. Then it re-reads the record and verifies the change landed before it writes a receipt.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3">
            <button type="button" onClick={onEnter} className="btn btn-solid px-4 py-2 text-[13px]">
              Open the console
              <Icon name="arrowRight" size={15} />
            </button>
            <a href="#receipt" className="btn px-4 py-2 text-[13px]">
              See a verified receipt
            </a>
          </div>

          <div className="mt-9 border-t border-bone-100/10 pt-3">
            <p className="font-mono text-[10px] leading-relaxed tracking-[0.04em] text-bone-500">
              SYNAPSE CLI 0.1.9
              <span className="mx-2 text-bone-700">·</span>
              2 HOSTED MCP SERVERS
              <span className="mx-2 text-bone-700">·</span>
              14 TYPED TOOLS
              <span className="mx-2 text-bone-700">·</span>
              41/41 CHECKS PASSED
            </p>
          </div>
        </div>

        <div className="min-w-0 lg:pt-2">
          <HeroDocket />
          <p className="mt-3 flex items-start gap-2 text-[10px] leading-relaxed text-bone-500">
            <Icon name="alert" size={12} className="mt-[1px] shrink-0 text-bone-500" />
            Recorded against a live local stack: Dolibarr 24.0.3 and Gitea 28.4.0, with both MCP servers hosted by Synapse.
          </p>
        </div>
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------- join */

const DOLIBARR_RECORDS = [
  { id: 'SO2612-0001', meta: 'sales order · Apex Components' },
  { id: 'SKU-ROTOR-01', meta: 'product · 12 on hand / 50 reorder' },
  { id: 'CU-APEX-001', meta: 'customer · Apex Components' },
];

const GITEA_RECORDS = [
  { id: 'Issue #1', meta: 'priority/high · late delivery' },
  { id: 'cust:CU-APEX-001', meta: 'label · verified customer link' },
  { id: '1 comment', meta: 'desk thread · approval recorded' },
];

function JoinSection() {
  return (
    <section id="join" className="relative mx-auto w-full max-w-[1180px] px-5 py-16 sm:px-8 lg:py-24">
      <Reveal>
        <h2 className="max-w-[24ch] text-balance text-[clamp(1.7rem,3.2vw,2.5rem)] font-bold leading-[1.06] tracking-[-0.028em] text-bone-50">
          Two systems that were never meant to talk.
        </h2>
        <p className="mt-4 max-w-measure text-pretty text-[13px] leading-[1.75] text-bone-400">
          Dolibarr holds the order, the stock and the supplier. Gitea holds the conversation. Nexus resolves the
          customer by a verified identifier, reads both, and states the correlation it used — never an assumed one.
        </p>
      </Reveal>

      <Reveal delay={80} className="mt-10">
        <div className="panel overflow-hidden">
          <div className="grid grid-cols-1 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] sm:items-stretch">
            <div className="min-w-0 p-4 sm:p-5">
              <div className="flex items-center gap-2">
                <span className="seal text-verdigris-400">Dolibarr</span>
                <span className="label">read credential</span>
              </div>
              <ul className="mt-3 space-y-0">
                {DOLIBARR_RECORDS.map((record, index) => (
                  <li
                    key={record.id}
                    className="flex items-center gap-3 border-t border-bone-100/[0.07] py-2 first:border-t-0"
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[11px] text-bone-100">{record.id}</span>
                      <span className="mt-0.5 block truncate text-[10px] text-bone-500">{record.meta}</span>
                    </span>
                    <span className="hidden shrink-0 font-mono text-[9px] uppercase tracking-[0.1em] text-verdigris-500 sm:block">
                      current
                    </span>
                    <span className="h-px w-4 shrink-0 bg-brass-500/40" aria-hidden="true" />
                    <span className="font-mono text-[9px] text-bone-700" aria-hidden="true">
                      {String(index + 1).padStart(2, '0')}
                    </span>
                  </li>
                ))}
              </ul>
            </div>

            <div
              className="relative hidden w-px bg-gradient-to-b from-transparent via-brass-500/35 to-transparent sm:block"
              aria-hidden="true"
            >
              <span className="absolute left-1/2 top-1/2 flex h-6 w-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-brass-500/45 bg-ink-900 text-brass-400">
                <Icon name="link" size={12} />
              </span>
            </div>

            <div className="relative h-px w-full bg-gradient-to-r from-transparent via-brass-500/35 to-transparent sm:hidden" aria-hidden="true">
              <span className="absolute left-1/2 top-1/2 flex h-6 w-6 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border border-brass-500/45 bg-ink-900 text-brass-400">
                <Icon name="link" size={12} />
              </span>
            </div>

            <div className="min-w-0 p-4 sm:p-5">
              <div className="flex items-center gap-2">
                <span className="seal text-brass-400">Gitea</span>
                <span className="label">read credential</span>
              </div>
              <ul className="mt-3 space-y-0">
                {GITEA_RECORDS.map((record, index) => (
                  <li
                    key={record.id}
                    className="flex items-center gap-3 border-t border-bone-100/[0.07] py-2 first:border-t-0"
                  >
                    <span className="font-mono text-[9px] text-bone-700" aria-hidden="true">
                      {String(index + 1).padStart(2, '0')}
                    </span>
                    <span className="h-px w-4 shrink-0 bg-brass-500/40" aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[11px] text-bone-100">{record.id}</span>
                      <span className="mt-0.5 block truncate text-[10px] text-bone-500">{record.meta}</span>
                    </span>
                    <span className="hidden shrink-0 font-mono text-[9px] uppercase tracking-[0.1em] text-verdigris-500 sm:block">
                      current
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-bone-100/10 bg-ink-950/40 px-4 py-2.5 sm:px-5">
            <span className="label">correlation</span>
            <span className="font-mono text-[10px] text-bone-300">customer.name → organization.name</span>
            <Badge tone="good" icon="check">
              verified · exact match
            </Badge>
            <span className="ml-auto font-mono text-[9px] uppercase tracking-[0.1em] text-bone-500">
              provenance · mcp_stdio_tool
            </span>
          </div>
        </div>
      </Reveal>
    </section>
  );
}

/* ---------------------------------------------------------------- boundary */

const STEPS = [
  {
    key: 'Proposed',
    detail: 'The current record is read and hashed with the action.',
    field: 'pre_state.priority = "2 normal"',
  },
  {
    key: 'Signed',
    detail: 'HMAC-SHA256 over the canonical payload, with an expiry.',
    field: 'hmac 9f2c…a41d · 15 min',
  },
  {
    key: 'Executed',
    detail: 'One write, with the dedicated write credential.',
    field: 'POST /api/index.php/supplierorders',
  },
  {
    key: 'Verified',
    detail: 'The record is re-read and checked against the postcondition.',
    field: 'lines == 1 ✓',
  },
];

function BoundarySection() {
  return (
    <section id="boundary" className="relative border-y border-bone-100/10 bg-ink-900/60">
      <div className="mx-auto w-full max-w-[1180px] px-5 py-16 sm:px-8 lg:py-24">
        <Reveal>
          <h2 className="max-w-[26ch] text-balance text-[clamp(1.7rem,3.2vw,2.5rem)] font-bold leading-[1.06] tracking-[-0.028em] text-bone-50">
            The model can read. It cannot sign.
          </h2>
          <p className="mt-4 max-w-measure text-pretty text-[13px] leading-[1.75] text-bone-400">
            A proposal is not an action. It has to survive validation, a live re-read, canonical hashing, an expiry,
            a role check and an idempotency key before anything reaches a vendor API.
          </p>
        </Reveal>

        <Reveal delay={80} className="mt-10">
          <ol className="relative grid gap-0 sm:grid-cols-2 lg:grid-cols-4">
            <span
              className="pointer-events-none absolute left-0 right-0 top-[13px] hidden h-px bg-gradient-to-r from-brass-500/10 via-brass-500/40 to-verdigris-500/40 lg:block"
              aria-hidden="true"
            />
            {STEPS.map((step, index) => (
              <li key={step.key} className="relative border-t border-bone-100/10 pt-5 sm:border-t-0 sm:pt-0">
                <div className="flex items-center gap-2 lg:block">
                  <span
                    className={`relative z-10 flex h-[27px] w-[27px] items-center justify-center rounded-full border bg-ink-900 ${
                      index === STEPS.length - 1
                        ? 'border-verdigris-500/60 text-verdigris-400'
                        : 'border-brass-500/50 text-brass-400'
                    }`}
                  >
                    <Icon name={index === STEPS.length - 1 ? 'check' : 'clock'} size={13} />
                  </span>
                  <span className="font-mono text-[10px] uppercase tracking-[0.16em] text-bone-300 lg:mt-3 lg:block">
                    {step.key}
                  </span>
                </div>
                <p className="mt-2 max-w-[26ch] text-[11px] leading-relaxed text-bone-500">{step.detail}</p>
                <p className="mt-2 truncate font-mono text-[10px] text-bone-400">{step.field}</p>
              </li>
            ))}
          </ol>
        </Reveal>

        <Reveal delay={140} className="mt-10">
          <div className="grid gap-3 sm:grid-cols-3">
            {[
              {
                icon: 'lock' as const,
                title: 'Two credentials per system',
                body: 'The read path cannot write. The write path never runs without an approval.',
              },
              {
                icon: 'shield' as const,
                title: 'Role boundary in code',
                body: 'An analyst investigates freely and receives 403 on any approval. The UI cannot grant it.',
              },
              {
                icon: 'copy' as const,
                title: 'Replay writes nothing',
                body: 'Deciding an executed approval returns duplicate: true. The external record gains no second write.',
              },
            ].map((item) => (
              <div key={item.title} className="panel p-3.5">
                <span className="text-brass-400">
                  <Icon name={item.icon} size={15} />
                </span>
                <h3 className="mt-2 text-[12px] font-semibold text-bone-100">{item.title}</h3>
                <p className="mt-1 text-[11px] leading-relaxed text-bone-500">{item.body}</p>
              </div>
            ))}
          </div>
        </Reveal>
      </div>
    </section>
  );
}

/* ----------------------------------------------------------------- receipt */

const CHECKS = [
  { label: 'order exists in Dolibarr', value: 'id 3', ok: true },
  { label: 'supplier matches', value: 'SUP-MER-001', ok: true },
  { label: 'line quantities match', value: '88 × SKU-ROTOR-01', ok: true },
  { label: 'order still draft', value: 'DRAFT', ok: true },
];

function ReceiptSection() {
  return (
    <section id="receipt" className="mx-auto w-full max-w-[1180px] px-5 py-16 sm:px-8 lg:py-24">
      <div className="grid gap-10 lg:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] lg:gap-14">
        <Reveal>
          <h2 className="max-w-[22ch] text-balance text-[clamp(1.7rem,3.2vw,2.5rem)] font-bold leading-[1.06] tracking-[-0.028em] text-bone-50">
            The change returned 200. That is not proof.
          </h2>
          <p className="mt-4 max-w-measure text-pretty text-[13px] leading-[1.75] text-bone-400">
            After the write, Nexus re-reads the record with the read credential and checks the specific
            postcondition it promised. A failed check is <span className="text-oxblood-300">EXECUTION_FAILED</span>,
            not a success. The result is written to an immutable receipt.
          </p>

          <dl className="mt-6 grid grid-cols-2 gap-x-6 gap-y-4 border-t border-bone-100/10 pt-5">
            {[
              ['Approver', 'maya.lin'],
              ['Role', 'operations_manager'],
              ['Execution', 'EXE-3B90'],
              ['Postcondition', 'verified'],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="label">{label}</dt>
                <dd className="mt-1 font-mono text-[11px] text-bone-200">{value}</dd>
              </div>
            ))}
          </dl>

          <div className="mt-6 flex flex-wrap items-center gap-2">
            <Badge tone="good" icon="check">
              verified outcome
            </Badge>
            <span className="font-mono text-[10px] text-bone-500">
              receipt · sha256 4b1e…09c2
            </span>
          </div>
        </Reveal>

        <Reveal delay={90}>
          <div className="docket relative">
            <div className="flex items-center gap-2 border-b border-bone-100/10 px-4 py-2.5">
              <span className="label">Action receipt</span>
              <span className="font-mono text-[10px] text-bone-500">EXE-3B90</span>
              <span className="ml-auto">
                <StatusPill status="SUCCEEDED" />
              </span>
            </div>

            <div className="grid grid-cols-2 gap-x-4 gap-y-3 border-b border-bone-100/10 px-4 py-3.5">
              <div>
                <div className="label">Action</div>
                <div className="mt-1 font-mono text-[11px] text-bone-100">dolibarr.create_supplier_order</div>
              </div>
              <div>
                <div className="label">Target</div>
                <div className="mt-1 font-mono text-[11px] text-bone-100">SUP-MER-001</div>
              </div>
              <div>
                <div className="label">Observed before</div>
                <div className="mt-1 font-mono text-[11px] text-bone-300">stock 12 / reorder 50</div>
              </div>
              <div>
                <div className="label">Observed after</div>
                <div className="mt-1 font-mono text-[11px] text-verdigris-300">draft order · 88 units</div>
              </div>
            </div>

            <div className="px-4 py-3">
              <div className="label">Postcondition checks</div>
              <ul className="mt-2 space-y-1.5">
                {CHECKS.map((check) => (
                  <li key={check.label} className="flex items-center gap-2.5">
                    <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full border border-verdigris-500/45 text-verdigris-400">
                      <Icon name="check" size={10} />
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[11px] text-bone-300">{check.label}</span>
                    <span className="shrink-0 font-mono text-[10px] text-bone-500">{check.value}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="flex items-center gap-3 border-t border-bone-100/10 px-4 py-2.5">
              <span className="font-mono text-[9px] uppercase tracking-[0.14em] text-bone-500">
                external record re-read
              </span>
              <span className="ml-auto text-verdigris-400">
                <Stamp tone="verdigris">verified</Stamp>
              </span>
            </div>
          </div>

          <p className="mt-3 text-[10px] leading-relaxed text-bone-500">
            Replaying the same approval returns <span className="font-mono text-bone-500">duplicate: true</span> and
            the external supplier order still carries exactly one line.
          </p>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ honest */

function HonestSection() {
  const states = [
    {
      state: 'UNCONFIGURED',
      tone: 'bad' as const,
      text: 'A base URL or credential pair is missing. The console names the exact variable to set.',
    },
    {
      state: 'UNREACHABLE',
      tone: 'bad' as const,
      text: 'The system did not answer. The investigation records a limitation and keeps going.',
    },
    {
      state: 'UNAVAILABLE',
      tone: 'warn' as const,
      text: 'A generated tool failed. Evidence is marked UNAVAILABLE. There is no silent fallback.',
    },
  ];

  return (
    <section className="border-y border-bone-100/10 bg-ink-900/60">
      <div className="mx-auto w-full max-w-[1180px] px-5 py-14 sm:px-8">
        <Reveal className="grid gap-8 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)] lg:gap-14">
          <div>
            <h2 className="text-balance text-[clamp(1.4rem,2.4vw,1.85rem)] font-bold leading-[1.12] tracking-[-0.024em] text-bone-50">
              When a system is down, it says so.
            </h2>
            <p className="mt-3 max-w-[42ch] text-[12px] leading-relaxed text-bone-500">
              Missing configuration never produces invented data. The integration reports its real state and the
              console shows the reason.
            </p>
          </div>
          <ul className="grid gap-3 sm:grid-cols-3">
            {states.map((item) => (
              <li key={item.state} className="border-t border-bone-100/10 pt-3">
                <Badge tone={item.tone}>{item.state}</Badge>
                <p className="mt-2 text-[11px] leading-relaxed text-bone-500">{item.text}</p>
              </li>
            ))}
          </ul>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------- close */

function CloseSection({ onEnter }: { onEnter: () => void }) {
  return (
    <section className="relative overflow-hidden">
      <div className="pointer-events-none absolute inset-0 ledger-grid opacity-60" aria-hidden="true" />
      <div className="relative mx-auto w-full max-w-[1180px] px-5 py-20 sm:px-8 lg:py-28">
        <Reveal className="mx-auto max-w-[46rem] text-center">
          <h2 className="text-balance text-[clamp(1.9rem,4vw,3.1rem)] font-bold leading-[1.02] tracking-[-0.032em] text-bone-50">
            Open the console and ask it something.
          </h2>
          <p className="mx-auto mt-4 max-w-[54ch] text-pretty text-[13px] leading-[1.75] text-bone-400">
            Three seeded operators, each with a different authority boundary. Sign in as an analyst to investigate,
            or as a manager to approve.
          </p>

          <div className="mt-8 flex justify-center">
            <button type="button" onClick={onEnter} className="btn btn-solid px-5 py-2.5 text-[13px]">
              Open the console
              <Icon name="arrowRight" size={15} />
            </button>
          </div>

          <ul className="mt-8 flex flex-wrap items-center justify-center gap-x-3 gap-y-2">
            {OPERATORS.map((operator) => (
              <li key={operator.username} className="chip border-bone-100/10 bg-transparent text-bone-400">
                <span className="font-mono text-[10px] text-bone-200">{operator.username}</span>
                <span className="text-bone-500">{operator.role}</span>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-[10px] text-bone-500">
            Demo identities. Replace before any real deployment.
          </p>
        </Reveal>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ footer */

function Footer() {
  return (
    <footer className="border-t border-bone-100/10">
      <div className="mx-auto flex w-full max-w-[1180px] flex-col gap-4 px-5 py-8 sm:px-8 md:flex-row md:items-center">
        <Wordmark onEnter={() => undefined} />
        <p className="font-mono text-[10px] leading-relaxed text-bone-500 md:ml-auto md:text-right">
          MCP servers hosted by Synapse · Dolibarr + Gitea
          <br />
          Verified against a live local stack. Every mutation re-read and checked.
        </p>
      </div>
    </footer>
  );
}

/* -------------------------------------------------------------------- page */

export function HomeView({ onEnter }: { onEnter: () => void }) {
  return (
    <div className="min-h-screen bg-ink-950">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-sm focus:border focus:border-brass-500/60 focus:bg-ink-900 focus:px-3 focus:py-2 focus:text-[12px] focus:text-bone-100"
      >
        Skip to content
      </a>
      <TopBar onEnter={onEnter} />
      <main id="main">
        <Hero onEnter={onEnter} />
        <Divider />
        <JoinSection />
        <BoundarySection />
        <ReceiptSection />
        <HonestSection />
        <CloseSection onEnter={onEnter} />
      </main>
      <Footer />
    </div>
  );
}
