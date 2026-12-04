# Migration Ledger — Synapse Nexus

This is the authoritative status file. Every claim here was either executed in
this environment (and observed) or is labelled as not verified with the exact
unblock action.

Status vocabulary:

- **IMPLEMENTED AND VERIFIED** — code exists and was executed here; the observed
  result is recorded.
- **IMPLEMENTED BUT NOT VERIFIED** — code exists, the path was not executed.
- **PARTIALLY IMPLEMENTED** — some of the described behaviour exists.
- **MOCKED** — a stand-in, never presented as the real thing.
- **NOT IMPLEMENTED** — absent.
- **BLOCKED BY EXTERNAL DEPENDENCY** — cannot run here; the unblock action is named.

## Environment baseline (measured 2026-12-04)

| Dependency | Result |
|---|---|
| Synapse CLI | `0.1.9` (`C:\Users\asus\AppData\Roaming\npm\synapse.CMD`) |
| Synapse account | **4 / 10 MCP servers used, 412 lines indexed** (`synapse info`) |
| Synapse hosted servers | Dolibarr `53aaa321-a0e7-441d-a648-eb23c1b8bb11` (9 tools), Gitea `6d230682-de3d-40b6-8c88-c2c5586af779` (5 tools) |
| Synapse build provider | Groq `openai/gpt-oss-120b` (set globally with `synapse model set`) |
| Dolibarr | 24.0.3 on `http://127.0.0.1:8081`, MariaDB 11.4.14 on `:3307` |
| Gitea | 28.4.0 on `http://127.0.0.1:3000` |
| Python | 3.11.15 (`.venv`); 3.12.5 also present |
| `mcp` | `1.30.0`, pinned `>=1.0.0,<2.0.0` (generated servers import `mcp.server.fastmcp`) |
| Node / npm | `v22.15.0` / `11.7.0` |
| Primary model | Groq `openai/gpt-oss-120b` |
| Fallback model | SIE `deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| Embedding model | SIE `BAAI/bge-m3` (1024 dims) |

## Phase status

| Phase | Status | Evidence |
|---|---|---|
| 0. Repository audit | IMPLEMENTED AND VERIFIED | `docs/AUDIT_BASELINE.md` |
| 1. External app integration surface | IMPLEMENTED AND VERIFIED | `integrations/dolibarr/main.py` (9 routes), `integrations/gitea/main.py` (5 routes); both started and answered `/openapi.json` over real HTTP |
| 2. Genuine Synapse build | IMPLEMENTED AND VERIFIED | Hosted builds `BLD-27B6BF18BB` (Dolibarr, 9 tools) and `BLD-D2BE9E6C2D` (Gitea, 5 tools), both `SUCCEEDED`, recorded in `synapse_builds` with `transport=hosted` and the server ids |
| 3. MCP servers over stdio | IMPLEMENTED AND VERIFIED | Hosted servers reached through `@2ndbrainlabs-ai/synapse-mcp`; provenance `synapse_hosted_mcp` observed in live investigation evidence. Local generated servers also verified with provenance `mcp_stdio_tool` |
| 4. Governed execution | IMPLEMENTED AND VERIFIED | Gitea comment and Dolibarr supplier order: proposal → signature → RBAC → execute → re-fetch → postconditions → receipt |
| 5. Investigation workflows | IMPLEMENTED AND VERIFIED | `fulfilment`, `support_escalation`, `inventory`, `customer_360`, and deterministic `blast_radius`; tests cover exact-SKU linkage and refusal to guess from a name |
| 6. Frontend console | IMPLEMENTED AND VERIFIED | production build (44 modules, 277.57 kB JS / 39.19 kB CSS) served by the API; investigation view renders coverage, freshness, verified links, registry version and blast radius; Capability Studio supports registry-version switching, per-capability detail and review; Change timeline, Relationship explorer and a notification centre are wired in; SSE uses a minted single-use stream token |
| 7. Test suite | IMPLEMENTED AND VERIFIED | `pytest -q` → **117 passed, 4 warnings** (observed 2026-12-04) |
| 8. End-to-end verification | IMPLEMENTED BUT NOT VERIFIED IN THIS PASS | the live stack was not running locally during this pass; re-run `scripts/verify_end_to_end.py` → previously 46/46, and `scripts/verify_council.py` → previously 26/26 |
| 9. Live vendor instances | IMPLEMENTED BUT NOT VERIFIED IN THIS PASS | Dolibarr 24.0.3 and Gitea 28.4.0 remain the pinned targets; their containers/processes were stopped when this pass ran |
| 10. Multi-model routing | IMPLEMENTED AND VERIFIED | `scripts/check_sie.py` → models, 1024-dim encode, chat completion, semantic intent assist |
| 11. P0 access control | IMPLEMENTED AND VERIFIED | global auth middleware with an explicit public allowlist; SSE requires a short-lived single-use stream token; demo seed defaults off; live mode refuses to start without persistent JWT/approval secrets; tests cover 401/403 |
| 12. P0 governed execution | IMPLEMENTED AND VERIFIED | stale-state rejection, atomic claim, separation of duties, complete product-ID/unit-price postconditions, `OUTCOME_UNKNOWN` and reconciliation; adversarial tests pass |
| 13. P0 investigation integrity | IMPLEMENTED AND VERIFIED | no supplier fallback, name mentions stay candidates, failed calls keep attempted transport, confidence is decomposed into coverage/freshness/verified links |
| 14. P1 Synapse capability lifecycle | IMPLEMENTED AND VERIFIED | versioned registry, adoption after build, new tools `PENDING_REVIEW` until reviewed, MCP session restart on refresh, strict mode strips direct capabilities; `tests/test_v4_capability_adoption.py` |
| 15. P2 relationship graph | IMPLEMENTED AND VERIFIED | SQLite `relationships` table (schema v9) with source/target, method, verification status and last-verified time; investigations persist verified edges and keep candidates `PENDING`; `GET /api/nexus/relationships` |
| 16. CI guard rails | IMPLEMENTED AND VERIFIED | `.github/workflows/ci.yml` runs pytest, secret scan, audit/backup smoke test, frontend build and the Playwright suite; [GitHub Actions run 47295564613](https://github.com/demonstrikkk/synapse-nexus-copilot/actions/runs/47295564613) passed the earlier two jobs (observed 2026-12-04). The expanded workflow has not yet run on GitHub |
| 17. P4 new-tool discovery | PARTIALLY IMPLEMENTED | a real read-only `/stock/risk` view exists in the Dolibarr adapter and is unit-tested; a discovered capability is invoked by the engine and cited as evidence (`tests/test_v4_investigation.py`). The live `synapse build --auto --discover` → `PENDING_REVIEW` → review → invoke run is still pending because the vendor containers were being recreated during this pass |
| 18. P5 adaptive investigation | IMPLEMENTED AND VERIFIED | `agent_orchestrator/orchestration/adaptive.py` states evidence needs per intent, detects gaps, selects at most two review-approved follow-ups (discovered first), runs them, flags contradictions and returns the plan with remaining gaps; `tests/test_adaptive.py` |
| 19. P6 temporal intelligence | IMPLEMENTED AND VERIFIED | schema v10 `source_change_events` with unique dedup key, per-record sequence, `OUT_OF_ORDER` marking, `POST /api/nexus/changes/ingest`, list/detail/refresh routes, deterministic graph impact; `tests/test_source_changes.py`. Real vendor webhook wiring is not configured |
| 20. P7 operator UX and browser tests | IMPLEMENTED AND VERIFIED | Change timeline, Relationship/impact explorer, approvals, Capability Studio (version selector, detail rows, review confirmation), notification centre and blast-radius surfaces; public secret-free `/api/nexus/health` feeds the sign-in state; `frontend/e2e/nexus.spec.ts` under Chromium and Pixel 7 → **15 passed, 1 skipped** (desktop-only mobile-nav test skipped on desktop) |
| 21. P8 audit integrity | IMPLEMENTED AND VERIFIED | schema v11 `prev_hash`/`entry_hash` chain; `GET /api/nexus/audit/verify` and `scripts/verify_audit.py`; tampering test flips an outcome and the verifier reports the first broken id |
| 22. P8 rate limiting | IMPLEMENTED AND VERIFIED | in-process sliding window per client+credential, `NEXUS_RATE_LIMIT_PER_MINUTE` (default 300), `429` with `Retry-After`; test exercises the reject path |
| 23. P8 backup and operations | IMPLEMENTED AND VERIFIED | `scripts/backup_control_db.py` uses the SQLite online backup API, integrity-checks the copy, writes a SHA-256 sidecar and prunes; executed against a temporary control DB. `docs/OPERATIONS.md` covers TLS, rotation, restore and known limits |
| 24. Ground-truth question set | IMPLEMENTED AND VERIFIED | 30 cross-system questions with expected records, arithmetic and uncertainty rules in `docs/GROUND_TRUTH_QUESTIONS.md`; 14 deterministic checks in `tests/test_ground_truth.py` (observed passing) |

## Live vendors

| Item | Status | Detail |
|---|---|---|
| Dolibarr REST adapter | IMPLEMENTED AND VERIFIED | exercised over real HTTP against 24.0.3 |
| Gitea REST adapter | IMPLEMENTED AND VERIFIED | exercised over real HTTP against 28.4.0 |
| Read/write credential separation | IMPLEMENTED AND VERIFIED | `nexus-reader` vs `nexus-writer`; `nexus-read` vs `nexus-write` tokens. Read credential rejected with `403` on write (asserted by the verifier) |
| Demo data | IMPLEMENTED AND VERIFIED | `scripts/seed_vendors.py`, idempotent; Apex `CU-APEX-001`, Northwind `CU-NORTH-002`, Meridian `SUP-MER-001`, `SKU-ROTOR-01`, `SKU-BEARING-02`, sales order `SO2612-0001`, Gitea issues #1/#2/#3 (issue #1 names `SKU-ROTOR-01`; issue #3 names no SKU, so it exercises the refusal path) |
| Hosted MCP reachability | IMPLEMENTED AND VERIFIED | the bridge calls `http://127.0.0.1:8121/8122` from this machine; 4 Dolibarr + 1 Gitea evidence rows returned `CURRENT` |

## Observed live runs

| Run | Result |
|---|---|
| Hosted investigation `INV-42692A47` | 4 Dolibarr + 1 Gitea evidence rows, all `provenance=synapse_hosted_mcp`, `retrieval_status=CURRENT`, `status=COMPLETED` |
| `GET /integrations/dolibarr/mcp/call` → `list_customers` | returned the real Apex / Northwind / Probe rows through the hosted server |
| Gitea comment approval | approved → executed → 3/3 postconditions passed → receipt |
| Dolibarr supplier order | 88 × `SKU-ROTOR-01` from Meridian → `EXECUTED` / `SUCCEEDED`, 5/5 postconditions passed, post-state `{"id":3,"ref":"(PROV3)","supplier_id":4,"lines":1,"status":"DRAFT"}` |
| Idempotent re-approval | no second comment written; the same receipt is returned |

## Council pipeline (opt-in, additive)

`agent_orchestrator/council/` is a LangGraph pipeline that runs four specialists
(`fulfilment`, `support`, `finance`, `risk`) over the same verified evidence,
has them critique each other, and derives the verdict from deterministic rules in
`consensus.py`. It is gated behind `NEXUS_COUNCIL_ENABLED` (default **false**);
when false `/api/council/status` reports `enabled: false`, every mutating council
route refuses with `409`, and no existing route or view changes. The single-engine
investigation path is still the product default.

| Item | Status | Evidence |
|---|---|---|
| LangGraph topology (`v1`–`v5`) | IMPLEMENTED AND VERIFIED | `tests/test_council_pipeline.py` runs each graph with fake models; live `POST /api/council/runs` returned `COMPLETED` for v1/v3/v5 |
| Deterministic consensus | IMPLEMENTED AND VERIFIED | agreement, conflicts, decision and confidence computed in `consensus.py`; unit tests cover veto, conflict, no-evidence, no-quorum |
| Schema-validated specialist output | IMPLEMENTED AND VERIFIED | `sanitize_opinion` rejects malformed opinions and downgrades claims citing unknown evidence ids; a deterministic fallback opinion is used when a model call fails |
| Persisted runs, memory, A2A transcript | IMPLEMENTED AND VERIFIED | `council_runs` / `council_memory` / `council_messages`; `GET /api/council/runs/{id}` and `/messages` returned the stored run |
| Semantic memory retrieval (RAG) | IMPLEMENTED BUT NOT VERIFIED AT SCALE | SIE `bge-m3` embeddings with cosine ≥ 0.45 gate; exercised on single runs, not on a populated memory corpus |
| Tool forging | IMPLEMENTED AND VERIFIED | forged `dolibarr.supplier_prices` → module written → live Dolibarr call validated → analyst `403` → `maya.lin` `APPROVED` → registered capability returned live rows labelled `forged_tool` |
| Console section | IMPLEMENTED AND VERIFIED | `CouncilView` builds; section is inert when the council is disabled |
| Council better than baseline | NOT DEMONSTRATED | see the measured table below: the council costs more and, on this question, does not reach a different decision |

`scripts/verify_council.py` against the live stack: **26/26 checks passed**.

### Measured cost and outcome

`scripts/compare_council_variants.py`, same question
(`Why is the customer Apex Components delayed?`), live Dolibarr + Gitea, 5 evidence rows:

| Pipeline | Model calls | Tokens | Elapsed | Decision | Agreement | Confidence |
|---|---|---|---|---|---|---|
| baseline engine | — | — | 15.7 s | — | — | 0.90 |
| `v1_direct` | 1 | 488 | 24.2 s | CAUTION | 0.00 (no quorum) | 0.36 |
| `v3_supervisor` | 3 | 672 | 20.4 s | CAUTION | 0.50 | 0.48 |
| `v5_council` | 13 | 18,105 | 39.3 s | CAUTION | 0.65 | 0.52 |

The baseline confidence (0.90) and the council confidence are **different
quantities** and are not comparable: the baseline reports its own single-engine
confidence, while the council reports evidence depth × measured inter-agent
agreement. On this question the council adds deliberation, named conflicts and a
persisted transcript, at roughly 13× the model calls and 2.5× the wall time of the
baseline. It is exposed so the trade-off can be measured, not because it is
automatically better.

## Hardening added after the source audit

| Area | Status | Evidence |
|---|---|---|
| Backend auth on every sensitive route | IMPLEMENTED AND VERIFIED | global middleware rejects missing/invalid Bearer tokens; only `/`, `/console`, `/api/auth/login`, `/api/auth/stream-token`, `/api/health`, `/health`, `/favicon.ico` and static/docs prefixes are public |
| SSE token separation | IMPLEMENTED AND VERIFIED | `/api/auth/stream-token` mints a 60-second, single-use token; the stream rejects a long-lived JWT query parameter |
| Secret configuration | IMPLEMENTED AND VERIFIED | `auth.get_settings()` loads one config; live mode raises when `SYNAPSE_JWT_SECRET` or `SYNAPSE_APPROVAL_SECRET` is absent; API and runtime sign with the same bytes |
| Demo seeding | IMPLEMENTED AND VERIFIED | `NEXUS_DEMO_SEED=false` is the default; demo users are only created when explicitly enabled in a non-live environment; a bootstrap admin must change the first password |
| Approval freshness | IMPLEMENTED AND VERIFIED | approval re-fetches the target before mutation and returns `STALE_APPROVAL` if the signed pre-state no longer matches |
| Approval claim / double execution | IMPLEMENTED AND VERIFIED | `PENDING_APPROVAL → EXECUTION_CLAIMED` CAS; concurrent decisions produce exactly one execution |
| Separation of duties | IMPLEMENTED AND VERIFIED | approver cannot be the requester for governed mutating actions (`NEXUS_SOD_ACTIONS`) |
| Full postcondition | IMPLEMENTED AND VERIFIED | supplier-order receipt compares product IDs, quantities and unit prices, not just counts |
| Unknown outcome | IMPLEMENTED AND VERIFIED | transport/response failures after a mutation become `OUTCOME_UNKNOWN` with a reconciliation marker; a retry reconciles rather than blindly re-creating |
| Strict Synapse reads | IMPLEMENTED AND VERIFIED | `NEXUS_MODE=live` defaults to `strict_synapse`; every investigation read goes through an approved MCP capability, and direct adapters are stripped from the registry |
| Capability adoption | IMPLEMENTED AND VERIFIED | build success and MCP readiness are separate; refresh restarts the persistent MCP session, adopts the new tool list and invalidates the registry; new tools stay disabled until reviewed |
| Relationship verification | IMPLEMENTED AND VERIFIED | exact SKU / explicit reference produces `VERIFIED`; a customer-name mention is stored as `PENDING` and never counted as verified |
| Blast radius | IMPLEMENTED AND VERIFIED | issue → exact product → open order lines → customers/units/value with a published formula; no name-based product guessing |

## Old sandbox

`services/orders_erp` and `services/support_desk` remain in the tree so the legacy
tests keep passing, but they are off the product path: `run.py` only starts them
when `NEXUS_SANDBOX=1`, and the console never presents them as the integrated
systems. The legacy `/api/agent/*` and legacy discovery/config-export routes now
return `404` unless `NEXUS_LEGACY_SANDBOX=true`. The retired ERPNext/Zammad
adapters and clients live in `archive/legacy_vendors/`.

`scripts/demo_discover.ps1` now copies the real Dolibarr adapter, adds a new
endpoint, rebuilds with `synapse build --discover`, and prints the Nexus
adoption path (build → MCP refresh → `PENDING_REVIEW` → review) instead of the
retired Orders ERP example.

## Rejected artefact

An earlier Synapse **custom-mode** build was rejected: it composed an invented
high-level tool instead of exposing the real surface, and it could not be
verified against a live system. The product path is the **auto** track only.

## Known gaps

| Gap | Status | Notes |
|---|---|---|
| Live end-to-end verifier after the hardening pass | BLOCKED BY ENVIRONMENT IN THIS PASS | Dolibarr/Gitea were not running locally, so the previously observed 46/46 was not re-executed; start the pinned vendors and run `scripts/verify_end_to_end.py` |
| CI workflow observed on GitHub | IMPLEMENTED AND VERIFIED | [Run 47295564613](https://github.com/demonstrikkk/synapse-nexus-copilot/actions/runs/47295564613) passed both the backend and frontend jobs |
| Full click-through browser suite | IMPLEMENTED AND VERIFIED | `frontend/e2e/nexus.spec.ts` under Chromium and Pixel 7 → **15 passed, 1 desktop-only skip** (observed 2026-12-04); runs against the production build with a mocked API, not live vendors |
| Hosted build from a remote machine | BLOCKED BY EXTERNAL DEPENDENCY | the hosted runner must reach the adapter. It reaches `127.0.0.1` from this machine; a remote deployment needs a public adapter URL |
| Seed credentials shown on the sign-in screen | IMPLEMENTED, DEMO-ONLY | remove before any real deployment |
| Gitea / Dolibarr behind TLS | NOT IMPLEMENTED | both run over plain HTTP locally; the clients support `verify_tls` |
| Rate limiting on the console API | IMPLEMENTED AND VERIFIED | in-process per-replica limiter; a multi-replica deployment still needs a gateway quota (`docs/OPERATIONS.md`) |
| Multi-tenant isolation | NOT IMPLEMENTED | single-tenant by design |
