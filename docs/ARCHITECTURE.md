# Architecture

## 1. Responsibility boundaries

```mermaid
flowchart LR
    operator(["Operator<br/>browser"])
    spa["React console + landing<br/>frontend/dist"]
    api["REST API + SSE<br/>api/nexus_routes.py"]
    engine["Investigation engine<br/>orchestration/"]
    council["Council pipeline<br/>council/ · opt-in"]
    gov["Governance + execution<br/>governance/approval.py"]
    reg["Capability registry"]
    db[("SQLite control DB")]
    adap_erp["Dolibarr adapter :8121"]
    adap_its["Gitea adapter :8122"]
    dolibarr["Dolibarr 24.0.3 · :8081"]
    gitea["Gitea 28.4.0 · :3000"]
    synapse["Synapse CLI 0.1.9<br/>hosted MCP servers"]
    groq["Groq · gpt-oss-120b"]
    sie["SIE · DeepSeek fallback + bge-m3"]

    operator --> spa --> api
    api --> engine
    api --> council
    api --> gov
    api --> db
    engine --> reg
    council --> reg
    reg -->|"direct_adapter"| adap_erp
    reg -->|"direct_adapter"| adap_its
    reg -->|"synapse_hosted_mcp"| synapse
    synapse --> adap_erp
    synapse --> adap_its
    adap_erp --> dolibarr
    adap_its --> gitea
    gov -->|"write credentials"| adap_erp
    gov -->|"write credentials"| adap_its
    engine --> groq
    engine --> sie
    council --> groq
    council --> sie
```

The full set of diagrams - system context, module map, investigation and
approval sequences, council topology, data model, and deployment - lives in
[`docs/ARCHITECTURE_DIAGRAM.md`](ARCHITECTURE_DIAGRAM.md).

**The model never owns a decision that has consequences.** It may classify a
question, extract identifiers, and phrase a summary. The backend owns
authentication, authorisation, the numbers, the evidence model, approvals,
idempotency, mutations, and verification.

## 2. Capability registry

`orchestration/capabilities.py` is the single controlled path to an external
system. Each capability has a canonical name, a typed input schema, a target
integration, and an implementation.

Implementation is chosen at runtime:

| Condition | Implementation | Provenance |
|---|---|---|
| a `SUCCEEDED` build recorded a hosted server and `SYNAPSE_API_KEY` is present | `@2ndbrainlabs-ai/synapse-mcp` bridge to the Synapse service | `synapse_hosted_mcp` |
| a `SUCCEEDED` build recorded the tool **and** the generated server file exists | generated MCP server over stdio | `mcp_stdio_tool` |
| otherwise | direct vendor client | `direct_adapter` |

`SYNAPSE_MCP_TRANSPORT` controls the preference: `auto` (hosted first, local
fallback), `hosted` (require the service), `local` (only the generated file).

There is no silent fallback inside a chosen path. If the hosted server fails to
start or the tool call errors, the registry raises `CapabilityError`, and the
investigation records an `UNAVAILABLE` evidence row. A missing integration is
visible, not hidden.

The registry also coerces scalar arguments to the type declared by the generated
tool schema. Synapse 0.1.9 types path parameters as strings even when the
FastAPI route declares an integer, so `get_sales_order(order_id=1)` is adapted at
the boundary instead of weakening either contract.

### Discovery and review lifecycle

A build or refresh never silently adds a callable tool:

1. `synapse build --auto --discover` (hosted or local) records the build and the
   tool contracts it actually returned.
2. Adoption bumps the registry version. Every tool that was not already approved
   is inserted with `review_status = PENDING_REVIEW` and `enabled = false`.
3. The MCP session is restarted, so the runtime sees the new tool list only after
   it has been recorded.
4. An administrator or operations manager reviews the capability in the console
   (`POST /api/nexus/capabilities/{id}/review`). Enabling it is audited; the
   registry is invalidated so the next investigation picks it up.
5. An enabled, non-built-in capability may be invoked by the adaptive pass and
   its output is stored as evidence with the same provenance rules as any other
   tool. A tool that is not enabled is never called.

The registry keeps previous versions (`GET /api/nexus/capabilities/registry?version=N`)
so a reviewer can see what changed without losing the active contract.

### Adaptive investigation

Fixed workflows remain the backbone. After a workflow completes, a bounded
adaptive pass (`orchestration/adaptive.py`) runs:

- it derives the evidence needs of the question and detects which needs the
  fixed workflow did not cover;
- it selects at most two reviewed, enabled capabilities and invokes them in
  parallel within the same budgets;
- it records the plan, the findings, the remaining gaps and any contradiction
  between sources;
- it is non-fatal: a failed follow-up becomes a limitation, not a failed
  investigation.

The pass cannot invent a tool, bypass RBAC, or widen the tool-call budget.

## 3. Evidence model

Every fact the investigation uses is an evidence record:

| Field | Meaning |
|---|---|
| `source_system` | `dolibarr` or `gitea` |
| `tool` | the capability that produced it, e.g. `dolibarr.list_sales_orders` |
| `provenance` | `synapse_hosted_mcp`, `mcp_stdio_tool`, or `direct_adapter` |
| `freshness` | `CURRENT`, `STALE`, `UNAVAILABLE`, `UNKNOWN`, `INVALID` |
| `observed` | the returned data, bounded by size |
| `content_hash` | SHA-256 of the observed payload |

Findings are classified so the UI never presents a guess as a fact:

- `SOURCE_FACT` — read directly from a vendor response;
- `DERIVED` — computed deterministically from facts (e.g. replenishment exposure);
- `MODEL_INTERPRETATION` — the model's reading of the facts;
- `HYPOTHESIS` — plausible, not confirmed;
- `RECOMMENDATION` — a proposed action;
- `APPROVED_ACTION` — a proposal a human accepted;
- `VERIFIED_OUTCOME` — a mutation confirmed by re-reading the vendor record.

Confidence is computed, never invented:
`min(0.95, 0.35 + 0.05 × current_evidence + 0.10 × verified_correlations)`,
and `0.0` when there is no evidence.

## 4. Bounded investigation

The engine is a bounded loop, not an open-ended agent:

- `NEXUS_MAX_TOOL_CALLS` (default 18)
- `NEXUS_MAX_INVESTIGATION_SECONDS` (default 90)
- `NEXUS_MAX_STEPS` (default 10)
- `NEXUS_MAX_CONCURRENT_CALLS` (default 3)
- `NEXUS_MAX_RESPONSE_BYTES` (default 2 MB)

Entity resolution happens before any data fetch. A customer is resolved by a
verified identifier — explicit Dolibarr id, exact email, exact customer code, or
exact name. If the match is ambiguous the investigation stops with
`NEEDS_CLARIFICATION` and lists the candidates; it does not guess.

Workflows: `fulfilment`, `support_escalation`, `inventory`, `customer_360`.

## 5. Approval and execution

`governance/approval.py` implements the lifecycle:

```
propose:
  load investigation → find action → read current vendor record (pre-state)
  → compute expected post-state → canonical JSON (includes pre-state)
  → SHA-256 hash → HMAC-SHA256 signature → idempotency key
  → PENDING_APPROVAL with expiry

decide(approve):
  replay check → expiry check → role check (per action type)
  → hash + signature verification (constant-time compare)
  → execute with the write credential
  → re-fetch the record
  → postcondition checks
  → receipt + audit event → EXECUTED or EXECUTION_FAILED
```

Role matrix:

| Action | Roles |
|---|---|
| `dolibarr.create_supplier_order` | `finance_approver`, `operations_manager`, `admin` |
| `gitea.comment_issue` | `operations_manager`, `admin` |

Postconditions are specific, not generic:

- issue: still exists, comment count increased by exactly one, comment body
  matches the approved body;
- supplier order: order exists, supplier matches, line count matches, quantities
  match, status is still `DRAFT`.

## 6. Events

Investigation events are persisted with a monotonic sequence number per
investigation and can be replayed from any sequence
(`GET /api/nexus/investigations/{id}/events?after=N`). The live view uses SSE.
No progress is fabricated: an event exists only after the step it describes.

## 7. Failure behaviour

| Failure | Result |
|---|---|
| vendor unreachable | integration `UNREACHABLE`, evidence `UNAVAILABLE`, investigation continues with a limitation |
| credentials missing | integration `UNCONFIGURED`, adapter returns `503` |
| hosted MCP server fails | `CapabilityError`, evidence `UNAVAILABLE`, no silent fallback |
| model output malformed | rejected; deterministic path continues |
| approval expired / tampered / wrong role | `409` / `409` / `403`, audited |
| execution postcondition fails | `EXECUTION_FAILED`, receipt records `verified: false` |

## 8. Control database

SQLite in WAL mode (`data/synapse_control.db`) holds only Nexus state:
`users`, `investigations`, `investigation_steps`, `investigation_events`,
`evidence_records`, `findings`, `approvals`, `workflow_executions`,
`execution_events`, `action_receipts`, `audit_events`, `synapse_builds`,
`generated_tools`, `integration_configs`, `integration_health`,
`model_invocations`, plus the opt-in `council_runs`, `council_memory`,
`council_messages` and `forged_tools`.

Business records live in Dolibarr and Gitea. Nexus never stores a copy of a
customer, order, issue, or supplier order.

## 9. Council pipeline (opt-in)

`agent_orchestrator/council/` is a LangGraph `StateGraph` that runs four
specialists over the same verified evidence and derives its verdict from
deterministic rules. It is additive and off by default: the routes are always
registered under `/api/council/*`, `/status` truthfully reports
`enabled: false`, and every mutating route refuses with `409` until
`NEXUS_COUNCIL_ENABLED=true`. No existing route changes either way.
It reuses the investigation engine for evidence, so it cannot read anything the
default path could not read, and it never mutates a vendor record.

See [COUNCIL.md](COUNCIL.md) for the specialists, the consensus math, the five
variants and the measured cost, and
[ARCHITECTURE_DIAGRAM.md](ARCHITECTURE_DIAGRAM.md) for the topology diagram.
