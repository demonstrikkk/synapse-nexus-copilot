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
| 5. Investigation workflows | IMPLEMENTED AND VERIFIED | `fulfilment`, `support_escalation`, `inventory`, `customer_360` |
| 6. Frontend console | IMPLEMENTED AND VERIFIED | production build (41 modules, 252.49 kB JS / 38.02 kB CSS) served by the API and rendered in a headless browser |
| 7. Test suite | IMPLEMENTED AND VERIFIED | `pytest -q` → **67 passed** |
| 8. End-to-end verification | IMPLEMENTED AND VERIFIED | `scripts/verify_end_to_end.py` against the live stack → **46/46 checks passed**; `scripts/verify_council.py` → **26/26** |
| 9. Live vendor instances | IMPLEMENTED AND VERIFIED | Dolibarr 24.0.3 and Gitea 28.4.0 installed, seeded, and read/written through the product |
| 10. Multi-model routing | IMPLEMENTED AND VERIFIED | `scripts/check_sie.py` → models, 1024-dim encode, chat completion, semantic intent assist |

## Live vendors

| Item | Status | Detail |
|---|---|---|
| Dolibarr REST adapter | IMPLEMENTED AND VERIFIED | exercised over real HTTP against 24.0.3 |
| Gitea REST adapter | IMPLEMENTED AND VERIFIED | exercised over real HTTP against 28.4.0 |
| Read/write credential separation | IMPLEMENTED AND VERIFIED | `nexus-reader` vs `nexus-writer`; `nexus-read` vs `nexus-write` tokens. Read credential rejected with `403` on write (asserted by the verifier) |
| Demo data | IMPLEMENTED AND VERIFIED | `scripts/seed_vendors.py`, idempotent; Apex `CU-APEX-001`, Northwind `CU-NORTH-002`, Meridian `SUPPLIER-MER-001`, `SKU-ROTOR-01`, `SKU-BEARING-02`, sales order `SO2612-0001`, Gitea issues #1/#2 |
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

## Old sandbox

`services/orders_erp` and `services/support_desk` remain in the tree so the legacy
tests keep passing, but they are off the product path: `run.py` only starts them
when `NEXUS_SANDBOX=1`, and the console never presents them as the integrated
systems. The legacy `/api/agent/*` routes are still mounted for the same reason.
The retired ERPNext/Zammad adapters and clients live in `archive/legacy_vendors/`.

## Rejected artefact

An earlier Synapse **custom-mode** build was rejected: it composed an invented
high-level tool instead of exposing the real surface, and it could not be
verified against a live system. The product path is the **auto** track only.

## Known gaps

| Gap | Status | Notes |
|---|---|---|
| Full click-through browser suite | PARTIALLY IMPLEMENTED | the built console is rendered and asserted in a headless browser (Edge `--dump-dom`); Playwright is not installed, so there is no scripted multi-step click-through |
| Hosted build from a remote machine | BLOCKED BY EXTERNAL DEPENDENCY | the hosted runner must reach the adapter. It reaches `127.0.0.1` from this machine; a remote deployment needs a public adapter URL |
| Seed credentials shown on the sign-in screen | IMPLEMENTED, DEMO-ONLY | remove before any real deployment |
| Gitea / Dolibarr behind TLS | NOT IMPLEMENTED | both run over plain HTTP locally; the clients support `verify_tls` |
| Rate limiting on the console API | NOT IMPLEMENTED | out of scope for this task |
| Multi-tenant isolation | NOT IMPLEMENTED | single-tenant by design |
