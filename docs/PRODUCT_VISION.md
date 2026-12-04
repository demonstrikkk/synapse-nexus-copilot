# Synapse Nexus — Product Vision

> Status claims live in [MIGRATION_LEDGER.md](MIGRATION_LEDGER.md). This document
> states what the product is for and the rules that keep it honest.

## Thesis

Operational questions cross system boundaries. A delayed customer order is
simultaneously a commercial commitment in Dolibarr and an engineering fact in
Gitea. Neither system can answer the whole question, and a chatbot that stitches
their text together cannot prove the answer.

Synapse Nexus is the layer that:

1. **discovers** the read capabilities each system exposes;
2. **investigates** a business question across those capabilities;
3. **proves** every claim with a source record, a retrieval time and a transport;
4. **calculates** impact deterministically instead of guessing;
5. **proposes** a scoped action and shows its pre-state;
6. **executes** only after a named human with the right role approves it;
7. **verifies** the external postcondition and writes a receipt;
8. **learns** when a capability changes, disappears, or is added.

The product proposition is the lifecycle, not a larger prompt. A new endpoint is
not useful until it can be discovered, reviewed, invoked, and audited.

## The two systems

| System | Role | What it knows |
|---|---|---|
| Dolibarr 24.0.3 | ERP / CRM | customers, suppliers, products, stock, sales orders, supplier orders |
| Gitea 28.4.0 | Engineering issue desk | repositories, issues, labels, comments |

Neither vendor is modified. Nexus talks to their official REST APIs through small
read-only adapters. Synapse builds the MCP servers from those adapters; Nexus
owns evidence, correlation, governance and the operator experience.

A name mentioned in prose is a **candidate** relationship. Only an exact code, a
label, or an explicit reference becomes a **verified** edge.

## Non-negotiable rules

### Synapse-first reads

In live mode the default investigation path is `strict_synapse`: every read goes
through an approved MCP capability, and a failed call is recorded as
`UNAVAILABLE` evidence with the attempted transport. There is no silent direct
adapter fallback. Direct adapters remain available for health, diagnostics and
governed writes.

### Deterministic facts, model interpretation

LLMs classify intent, phrase findings and explain trade-offs. They do not choose
records, compute quantities, invent identifiers or execute actions. Blast radius,
shortfall and exposure are deterministic functions with published formulas.

### Evidence before prose

Every finding carries evidence ids. Every evidence row carries source system,
record, retrieval status, freshness, provenance and the tool that produced it.
Confidence is decomposed into coverage, freshness and verified relationships, not
a single unexplained number.

### Capability lifecycle as a product surface

A Synapse build can add, change or remove tools. Nexus reconciles the real MCP
tool inventory into a versioned registry. New tools arrive disabled as
`PENDING_REVIEW`; an operator reviews the contract before invocation. A build
that succeeds but is not MCP-ready is not reported as ready.

### Governance is part of the answer

A mutation is proposed with a signed canonical payload, an expiry, a pre-state
read from the vendor, and a required role. Execution is atomic, idempotent and
separated from the requester. The record is re-read after the write; postconditions
are checked; an unknown outcome is reconciled rather than blindly retried.

## Product surfaces

- **Investigate** — one question, evidence with provenance, findings classified
  as source fact / derived / interpretation, proposed actions.
- **Impact Explorer** — issue → exact product → open order lines → customers,
  units, value and dates, with the formula and the confidence boundary visible.
- **Approvals and Executions** — pre-state, signature, role, postcondition checks,
  receipt, idempotent replay.
- **Capability Studio** — discovered tools, registry versions, review state,
  schema changes, bindings and drift.
- **Timeline and notifications** — what changed, what it affected, what needs a
  human next.
- **Observability** — investigations, tool calls, model invocations, executions,
  cost and latency.

The visual language is the Night-Shift Dispatch Docket: an operations desk, not a
generic analytics dashboard.

## Roadmap

| Phase | Outcome |
|---|---|
| P0 | Access control, approval integrity, investigation integrity |
| P1 | Versioned Synapse capability registry with review gating |
| P2 | Verified relationship graph and deterministic blast radius |
| P3 | Fresh end-to-end proof against the pinned live vendors |
| P4 | New-tool discovery, review, invocation and evidence adoption |
| P5 | Bounded adaptive planning, missing-evidence detection, contradiction handling |
| P6 | Event ingestion, deduplication, targeted refresh and change-triggered impact |
| P7 | Complete Workbench, Impact Explorer, Capability Studio, timeline, notifications and browser tests |
| P8 | Production security, TLS, rate limits, credential rotation, backup and deployment |

## Non-goals

- More agents for their own sake, or a mandatory council. The council stays opt-in
  and measured against the single-engine baseline.
- A fourth vendor before the two-system lifecycle is excellent.
- Neo4j or a large vector database. Relationships live in SQLite until measured
  scale demands otherwise.
- Autonomous writes for every tool. Writes stay governed and enumerated.
- Multi-tenancy before a single-tenant deployment is secure and operable.
- Decorative animation over operational clarity.

## Definition of done for the current milestone

1. The live verifier passes against the pinned Dolibarr and Gitea instances.
2. A real new read-only endpoint is discovered by `synapse build --auto --discover`,
   adopted as `PENDING_REVIEW`, reviewed, enabled, invoked inside an investigation,
   and its output appears as evidence.
3. Documentation, registry state and observed results agree.
