# The Council Pipeline

An **opt-in** LangGraph pipeline that puts four specialist agents around the same
verified evidence the single-engine path already retrieves, makes them critique
each other, and computes the verdict deterministically.

It is additive. With `NEXUS_COUNCIL_ENABLED` unset, nothing in this document is
reachable and the default investigation path is byte-for-byte the same as before.

```text
retrieve ──▶ gather ──▶ plan ──▶ deliberate ──▶ debate ──┐
                                   ▲                     │
                                   └──── revise ─────────┤
                                                         ▼
                                    forge ──▶ synthesize ──▶ persist ──▶ END
```

## Why it exists

The single engine is fast and predictable: classify intent, resolve entities,
run a fixed bounded workflow, answer. That is the right default for a clear
question. It is weak when the question is ambiguous, when two readings of the
same evidence are possible, or when a wrong answer costs money.

The council adds **adversarial deliberation** without giving the model any
authority it did not already have:

| Layer | Owner | Cannot be changed by a model |
|---|---|---|
| Intent, entity resolution | deterministic classifier | intent label, record ids |
| Evidence | investigation engine | provenance, freshness, retrieval status |
| Claims | specialists | evidence ids must exist in the run |
| Agreement, confidence | `consensus.py` | arithmetic is fixed |
| Decision | stance rules | any `BLOCK` vetoes |
| Mutation | existing approval flow | council never writes |

## The four specialists

Each has a different mandate and its own A2A card (`GET /api/council/agents`).

| Agent | Owns | Default bias |
|---|---|---|
| `fulfilment` | orders, order lines, stock, suppliers, delivery timing | proceed if stock is sufficient |
| `support` | issues, comments, labels, what the customer was told | caution while an issue is open |
| `finance` | quantities, unit cost, exposure, spend authority | recompute every number |
| `risk` | missing evidence, failure modes, policy, reversibility | block when evidence is thin |

A claim must cite an evidence id that exists in the run. `sanitize_opinion()`
drops invented ids and downgrades an uncited `SOURCE_FACT` to `HYPOTHESIS`, so
"the model said so" can never become a source fact.

## Deterministic consensus

`compute_consensus()` never asks a model for a score.

- **claim agreement** — Jaccard overlap of claim keys plus a stance-distance score;
- **critique agreement** — mean of `AGREE=1 / PARTIAL=0.5 / DISAGREE=0`;
- **agreement** = `0.7 × claim + 0.3 × critique`;
- **decision** — `INSUFFICIENT` if no current evidence or every specialist is
  insufficient; `BLOCK` if any specialist blocks; `CAUTION` if a conflict is
  unresolved below the 0.55 threshold; `PROCEED` only on a majority with
  agreement ≥ 0.55;
- **confidence** = `min(0.95, evidence_confidence × (0.6 + 0.4 × agreement))`.

Opposing claims on the same canonical key become an explicit `Conflict`, and the
merged finding is marked `CONTESTED` / `HYPOTHESIS` rather than quietly averaged.

## The five variants

| Variant | Topology | Specialists | Rounds | Memory/RAG | Forge | Expected model calls |
|---|---|---|---|---|---|---|
| `v1_direct` | single | 1 | 0 | no | no | 1 |
| `v2_plan_execute` | planner + bounded loop | — | 0 | no | no | 2–3 |
| `v3_supervisor` | supervisor, sequential | 3 | 0 | no | no | 2–4 |
| `v4_reflexion` | supervisor + critic | 4 | 1 | no | no | 4–6 |
| `v5_council` | full council | 4 | 2 | yes | yes | 10–16 |

`v5` is the most thorough and the most expensive. The point of shipping five is
that the trade-off is visible and measurable, not that `v5` is always right.

## Tool forging

When a specialist needs a read the registry does not expose, it files a
`ToolRequest`. The forge then:

1. maps the request to a **reviewed catalogue entry** (`FORGE_CATALOG`) that
   wraps an existing read-only vendor-client method;
2. refuses if the method does not exist or the adapter already exposes the route;
3. writes a real FastAPI module to `integrations/forged/`;
4. compiles it;
5. calls the vendor **live** with the read credential and checks the shape;
6. records `VALIDATED` and stops.

`APPROVED` requires a human with `operations_manager` or `admin`
(`POST /api/council/forge/{name}/approve`). Only approved tools are registered as
runtime capabilities, and only after a restart or a fresh registry. A forged
tool is a thin wrapper over a real vendor call — it never invents data.

## Memory and retrieval

`council_memory` stores one episodic record per `v5` run. Retrieval uses the SIE
`BAAI/bge-m3` embedding when available and token overlap otherwise. Memory hits
are shown to the specialists as `prior_cases` and returned in `memory_hits` with
the scoring method, so a retrieved case is never confused with fresh evidence.

## API

| Route | Purpose |
|---|---|
| `GET /api/council/status` | enabled flag, variants, agent cards, forge catalogue |
| `GET /api/council/variants` | the five topologies and their cost class |
| `GET /api/council/agents` | A2A-style agent cards |
| `POST /api/council/runs` | run a variant on a question |
| `GET /api/council/runs` | recent runs with agreement, tokens, latency |
| `GET /api/council/runs/{id}` | full stored result |
| `GET /api/council/runs/{id}/messages` | persisted A2A transcript |
| `GET /api/council/forge/catalogue` | reviewed forge targets |
| `POST /api/council/forge` | forge + validate one catalogue entry |
| `POST /api/council/forge/{name}/approve` | approve (operations_manager/admin) |
| `POST /api/council/forge/{name}/reject` | reject with a reason |

`POST /api/council/runs` requires a bearer token. `forge/approve` additionally
requires `operations_manager` or `admin`.

## Enabling it

```powershell
$env:NEXUS_COUNCIL_ENABLED='true'
.\.venv\Scripts\python.exe -m uvicorn agent_orchestrator.main:app --host 127.0.0.1 --port 8000
```

Dependencies: `langgraph>=1.2.0`, `langchain-core>=1.9.0` (in `requirements.txt`,
imported lazily so the default path does not need them).

Compare the pipelines on a live question:

```powershell
.\.venv\Scripts\python.exe scripts\compare_council_variants.py
```

## Honest status

See `docs/MIGRATION_LEDGER.md` for the current verification state of every
component. The council does not mutate vendor records: `proposed_actions` are
carried through from the investigation engine and still go through the existing
signed-approval, execution and postcondition-verification flow.

### Measured on the live stack (2026-12-04)

Same question (`Why is the customer Apex Components delayed?`), live Dolibarr +
Gitea, 5 evidence rows, via `scripts/compare_council_variants.py`:

| Pipeline | Model calls | Tokens | Elapsed | Decision | Agreement | Confidence |
|---|---|---|---|---|---|---|
| baseline engine | — | — | 15.7 s | — | — | 0.90 |
| `v1_direct` | 1 | 488 | 24.2 s | CAUTION | 0.00 (no quorum) | 0.36 |
| `v3_supervisor` | 3 | 672 | 20.4 s | CAUTION | 0.50 | 0.48 |
| `v5_council` | 13 | 18,105 | 39.3 s | CAUTION | 0.65 | 0.52 |

`scripts/verify_council.py` against the live stack: **26/26 checks passed**,
including a forged capability that returned live vendor rows labelled
`provenance=forged_tool`.

Two limits worth stating plainly:

1. The council was **not shown to be better than the baseline** on this question.
   Both reach CAUTION; the council spends ~13× the model calls and ~2.5× the wall
   time. Its value is the deliberation record (conflicts, dissent, transcript),
   not a stronger verdict.
2. The baseline confidence and the council confidence measure different things and
   must not be compared numerically.

