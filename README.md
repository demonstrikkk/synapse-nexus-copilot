# Synapse Nexus — Enterprise Operations Console

A cross-system operations copilot for two independent applications that were
never designed to talk to each other:

- **Dolibarr 24.0.3** (ERP/CRM: customers, suppliers, products, stock, sales
  orders, supplier orders)
- **Gitea 28.4.0** (issue desk: repositories, issues, labels, comments)

Nexus investigates a question across both systems, shows the evidence it used,
and — when a change is warranted — proposes it, waits for a named human with the
right role to approve it, executes it against the real vendor API, re-reads the
record, and verifies the postcondition before writing a receipt.

**The Synapse API key does the integration work.** Both MCP servers are built and
hosted by `@2ndbrainlabs-ai/synapse-cli` and reached through the official
`@2ndbrainlabs-ai/synapse-mcp` bridge, so every read tool call crosses the
Synapse service. See [docs/SYNAPSE_BUILD.md](docs/SYNAPSE_BUILD.md) for the exact
commands, server ids, and the local fallback.

---

## Status

| Area | Status | Evidence |
|---|---|---|
| Synapse hosted MCP servers | **Implemented and verified** | Dolibarr `53aaa321-…` (9 tools), Gitea `6d230682-…` (5 tools), `transport=hosted` recorded in the control DB |
| Hosted transport at runtime | **Implemented and verified** | investigation `INV-42692A47` returned 4 Dolibarr + 1 Gitea evidence rows with `provenance=synapse_hosted_mcp`, all `CURRENT` |
| Dolibarr + Gitea REST clients | **Implemented and verified** | real HTTP against the installed vendors, not a protocol double |
| Investigation workflows | **Implemented and verified** | fulfilment, support escalation, inventory replenishment, customer 360, deterministic blast radius |
| Approval → execute → verify → receipt | **Implemented and verified** | stale-state rejection, atomic claim, separation of duties, product/price postconditions, `OUTCOME_UNKNOWN` reconcile; Gitea comment 3/3 checks, Dolibarr supplier order 5/5 checks |
| Access control | **Implemented and verified** | backend auth middleware with an explicit public allowlist; single-use SSE stream tokens; demo seed off by default; live mode requires persistent secrets |
| Synapse capability lifecycle | **Implemented and verified** | versioned registry, `--discover` adoption, `PENDING_REVIEW` gating, MCP session restart on refresh, strict reads with no direct fallback, and a registry review studio in the console |
| Relationship graph | **Implemented and verified** | SQLite edges with source/target, method and `VERIFIED` / `PENDING` status; name mentions never become verified links |
| Enterprise console | **Implemented and verified** | production build served by the API; investigation view shows coverage, freshness, verified links, registry version and blast radius; change timeline, relationship/impact explorer, approvals, capability studio and a notification centre; Playwright suite under Chromium and Pixel 7 |
| Change intelligence | **Implemented and verified** | schema v10 change ledger with dedup, per-record ordering and deterministic graph impact; `/api/nexus/changes/*`; webhook secret enforced |
| Audit integrity | **Implemented and verified** | schema v11 hash chain, `/api/nexus/audit/verify`, `scripts/verify_audit.py`; tampering test reports the first broken id |
| Rate limiting | **Implemented and verified** | in-process sliding window per client + credential, `429` with `Retry-After` |
| Backup and operations | **Implemented and verified** | `scripts/backup_control_db.py` (SQLite online backup, integrity check, SHA-256 sidecar) and `docs/OPERATIONS.md` |
| Ground-truth questions | **Implemented and verified** | 30 questions in `docs/GROUND_TRUTH_QUESTIONS.md`; 14 deterministic checks in `tests/test_ground_truth.py` |
| Test suite | **Implemented and verified** | `pytest -q` → 117 passed |
| CI guard rails | **Implemented and verified** | `.github/workflows/ci.yml` runs pytest, frontend build and `scripts/secret_scan.py`; [run 47295564613](https://github.com/demonstrikkk/synapse-nexus-copilot/actions/runs/47295564613) passed both jobs |
| Multi-model routing | **Implemented and verified** | Groq primary, SIE `DeepSeek-V4.1-Flash` fallback, SIE `bge-m3` semantic intent assist; `scripts/check_sie.py` passes against the live API |
| End-to-end verifier | **Implemented and verified** | `scripts/verify_end_to_end.py` → 46/46 checks against the live stack |
| Council pipeline (opt-in) | **Implemented and verified; not shown to beat the baseline** | `scripts/verify_council.py` → 26/26; measured at 13 model calls / 18k tokens / 39 s vs. 1 / 488 / 24 s for `v1`. See [docs/COUNCIL.md](docs/COUNCIL.md) |
| Hosted bridge on a locked-down network | **Partially verified** | the bridge runs locally and calls the adapters on `127.0.0.1`; a fully remote deployment needs the adapters reachable from Synapse |

Read [docs/MIGRATION_LEDGER.md](docs/MIGRATION_LEDGER.md) for the full, honest
status list.

---

## Architecture

```mermaid
flowchart TB
    UI["Operations console<br/>React + Vite"] -->|Bearer JWT| API["FastAPI control plane :8000"]
    API --> AUTH["JWT auth + RBAC"]
    API --> ORCH["Bounded investigation engine"]
    API --> GOV["Approval + execution engine"]
    API --> DB[("Control DB (SQLite WAL)<br/>investigations, evidence, approvals,<br/>executions, receipts, audit")]

    ORCH --> REG["Capability registry"]
    GOV --> REG

    REG -->|MCP stdio| HUB["MCP hub<br/>@2ndbrainlabs-ai/synapse-mcp"]
    HUB -->|Synapse API key| CLOUD["Synapse service<br/>hosted MCP servers"]
    CLOUD -->|HTTP, read credential| A1["Dolibarr read-only adapter :8121"]
    CLOUD -->|HTTP, read credential| A2["Gitea read-only adapter :8122"]
    A1 -->|Dolibarr REST| DOL["Dolibarr :8081"]
    A2 -->|Gitea REST| GIT["Gitea :3000"]

    GOV -->|HTTP, dedicated write credential| DOL
    GOV -->|HTTP, dedicated write token| GIT
```

Two credential pairs per vendor, by design:

- **read**: used by the adapters and therefore by every hosted MCP tool;
- **write**: used only by the execution engine, only after a signed approval.

The read path cannot write (verified: the read key is rejected with 403). The
write path never runs without an approval.

---

## Models

Three model roles, all optional except the primary:

| Role | Provider | Bound |
|---|---|---|
| Classification + narrative | Groq `openai/gpt-oss-120b` | schema-validated; may phrase, never decide |
| Fallback for both | Superlinked SIE `deepseek-ai/DeepSeek-V4.1-Flash-1017` | used only when the primary call fails |
| Semantic intent assist | Superlinked SIE `BAAI/bge-m3` (1024-dim) | intent label only, and only when the keyword baseline is inconclusive |

The deterministic classifier in `intelligence/intent.py` is the baseline in every
case. If every provider is unavailable the product still classifies, investigates,
proposes, approves, executes, and verifies — it just writes a shorter summary.
Every invocation is recorded in `model_invocations` with provider, model, latency,
status, and request/response hashes.

```powershell
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe scripts\check_sie.py
```

---

## Council (opt-in)

`agent_orchestrator/council/` is a LangGraph pipeline that puts four specialists
(`fulfilment`, `support`, `finance`, `risk`) around the same verified evidence,
lets them critique each other, and computes the verdict with deterministic rules.
It is **off by default**: `NEXUS_COUNCIL_ENABLED` gates the pipeline. The
`/api/council/*` routes are always registered, but `/status` reports
`enabled: false` and every mutating route refuses with `409` until the flag is
set. Nothing on the default path changes.

Five variants are exposed, from one model call to a full two-round council with
memory, retrieval and tool forging. Measured on the live stack with
`scripts/compare_council_variants.py` (same question, 5 evidence rows):

| Pipeline | Model calls | Tokens | Elapsed | Decision | Agreement | Confidence |
|---|---|---|---|---|---|---|
| baseline engine | — | — | 15.7 s | — | — | 0.90 |
| `v1_direct` | 1 | 488 | 24.2 s | CAUTION | 0.00 (no quorum) | 0.36 |
| `v3_supervisor` | 3 | 672 | 20.4 s | CAUTION | 0.50 | 0.48 |
| `v5_council` | 13 | 18,105 | 39.3 s | CAUTION | 0.65 | 0.52 |

The council is not free and is not automatically better: `v5` costs ~13× the
model calls and ~2.5× the wall time of the baseline for this question. The
numbers above are reported so the trade-off is visible. The baseline's `0.90` is
its own single-engine confidence; the council's number is evidence depth ×
measured agreement, so the two are not the same quantity.

What the council adds that the baseline does not have: explicit conflicts between
specialists, a persisted A2A transcript, deterministic agreement scoring, episodic
memory, and a **tool forge** that can wrap a reviewed read-only vendor method,
validate it with a live call, and require human approval before it becomes a
capability.

See [`docs/COUNCIL.md`](docs/COUNCIL.md) for the topology, the consensus math, and
the honest status of each part.

---

## Quick start

The vendors are installed in this workspace and must be running first:

| Service | URL | Credentials |
|---|---|---|
| Dolibarr | http://127.0.0.1:8081 | `nexusadmin` / `NexusDesk!2026` |
| Gitea | http://127.0.0.1:3000 | `nexus-admin` / `nexus-desk-2026` |
| MariaDB (Dolibarr) | http://127.0.0.1:3307 | `dolibarr` / `dolibarrpass` |

```powershell
# 1. Python dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Frontend (already built in frontend/dist; rebuild if you change it)
cd frontend; npm install; npm run build; cd ..

# 3. Configure (real keys; .env.local is gitignored)
Copy-Item .env.example .env.local

# 4. Seed the vendor data (idempotent)
.\.venv\Scripts\python.exe scripts\seed_vendors.py

# 5. Start the adapters + API + console
.\.venv\Scripts\python.exe run.py
# open http://127.0.0.1:8000/          the product page
# open http://127.0.0.1:8000/console   the operations console
```

`/` is the public product page: one worked investigation, the approval
boundary, and a verified receipt. `/console` is the operator surface behind
sign-in. Both are served from the same production build.

Sign in with a seeded operator:

| User | Password | Role | Can approve |
|---|---|---|---|
| `maya.lin` | `ops-manager-2026` | `operations_manager` | Gitea issue comments |
| `arjun.mehta` | `finance-2026` | `finance_approver` | Dolibarr supplier orders |
| `junior.analyst` | `analyst-2026` | `analyst` | nothing (read-only) |

These are demo users. Replace them before any real deployment.

### Verified demo questions

1. `Why is the delivery for SO2612-0001 delayed, and is there an open support issue?`
2. `Escalate issue 1, the rotor order is still unresolved.`
3. `Which products are at risk of a stock shortage?`

---

## What happens on a mutation

```
proposal
  → schema validation
  → current record re-read from the vendor
  → impact / dry-run
  → canonical serialisation (includes the observed pre-state)
  → HMAC-SHA256 signature
  → expiry (15 min)
  → authenticated approver
  → role check (finance_approver / operations_manager / admin)
  → signature verification
  → idempotency key
  → mutation with the write credential
  → re-fetch the record
  → postcondition checks
  → receipt + audit event
```

Replaying the same approval returns `duplicate: true` and does not write twice.
The verifier asserts both the external record change and the absence of a second
write.

---

## Verify it yourself

```powershell
# unit + API tests
.\.venv\Scripts\python.exe -m pytest -q

# full path against the live Dolibarr/Gitea stack
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py

# leave the stack running to click around
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py --keep
```

The verifier uses a consistent copy of the control database (SQLite backup API),
starts its own API on `:8010`, and cleans up the supplier order and issue comment
it creates.

Observed in this workspace (pytest and frontend build re-run 2026-12-04; the live verifier last ran against the earlier verified stack):

| Command | Result |
|---|---|
| `pytest -q` | 88 passed |
| `scripts\verify_end_to_end.py` | 46/46 checks passed (previous live run; not re-run after the hardening pass) |
| `npm run build` (frontend) | 41 modules, CSS 38.18 kB, JS 259.67 kB |

The end-to-end run covers: vendor and adapter health, recorded hosted builds,
hosted MCP provenance in evidence, monotonic replayable events, approval signing
and pre-state capture, role-based rejection, issue-comment mutation verified
against Gitea, idempotent replay, supplier-order creation verified against
Dolibarr, read credentials rejected for writes, receipts, and the console
rendering in a browser.

---

## Configuration

All configuration is environment-based; `.env.local` and `.env` are loaded at
startup and never override real process environment variables. See
[docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) for the full table.

The minimum for the live path:

```ini
NEXUS_MODE=live
SYNAPSE_JWT_SECRET=...            # generate a random value
SYNAPSE_APPROVAL_SECRET=...       # generate a different random value

DOLIBARR_BASE_URL=http://127.0.0.1:8081
DOLIBARR_API_KEY=...              # read-only user
DOLIBARR_WRITE_API_KEY=...        # separate write user

GITEA_BASE_URL=http://127.0.0.1:3000
GITEA_TOKEN=...                   # read-only token
GITEA_WRITE_TOKEN=...             # separate write token

SYNAPSE_MCP_TRANSPORT=auto        # auto | hosted | local
SYNAPSE_DOLIBARR_SERVER_ID=...
SYNAPSE_GITEA_SERVER_ID=...
```

Missing configuration never produces invented data: the integration reports
`UNCONFIGURED`, the adapters return `503`, and the console shows the real state.

---

## Repository layout

```
agent_orchestrator/
  api/nexus_routes.py          HTTP surface
  api/council_routes.py        opt-in council surface
  council/                     LangGraph specialists, consensus, memory, tool forge
  orchestration/               capability registry, investigation engine
  governance/approval.py       approval service + execution engine
  integrations/                Dolibarr/Gitea clients, MCP hub, Synapse CLI wrapper
  intelligence/                deterministic intent + entity resolution, LLM refinement
  persistence/                 control-DB repositories
integrations/
  dolibarr/                    read-only adapter + generated MCP server (local fallback)
  gitea/                       read-only adapter + generated MCP server (local fallback)
  forged/                      runtime-generated, live-validated read capabilities
frontend/                      React console (built into frontend/dist)
scripts/
  seed_vendors.py              idempotent Dolibarr/Gitea demo data
  verify_end_to_end.py         full-path verification against the live stack
  patch_synapse_servers.py     re-add query parameters dropped by the generator
  sync_generated_tools.py      refresh recorded tool contracts
archive/legacy_vendors/        retired ERPNext/Zammad code, off the product path
docs/                          architecture, environment, build provenance, status
```

The legacy sandbox services (`services/orders_erp`, `services/support_desk`)
remain for the old tests but are off the product path; they only start with
`NEXUS_SANDBOX=1`.

---

## Documentation

- [Migration ledger / status](docs/MIGRATION_LEDGER.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Architecture diagrams (Mermaid)](docs/ARCHITECTURE_DIAGRAM.md)
- [Council pipeline](docs/COUNCIL.md)
- [Environment configuration](docs/ENVIRONMENT.md)
- [Synapse CLI build provenance](docs/SYNAPSE_BUILD.md)
- [Security and compliance](docs/SECURITY_AND_COMPLIANCE.md)
- [Submission map](docs/SUBMISSION.md)
- [Demo script](docs/DEMO_SCRIPT.md)

## Security notes

- `.env.local` is gitignored and holds local secrets. Rotate every key that has
  been shared in a chat, a screenshot, or a recording.
- Build metadata redacts provider keys before it is persisted.
- The console's sign-in screen shows demo credentials on purpose. Remove that
  block before any real deployment.
