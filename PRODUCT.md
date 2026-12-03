# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Three operators share one console, each with a different authority boundary:

- **Operations manager** (`operations_manager`) — owns cross-system incidents: a late
  delivery that also has an open support issue, a customer escalation that needs a
  comment on the issue. Works from a desk or a laptop on the operations floor,
  often at the end of a shift with a queue already open.
- **Finance approver** (`finance_approver`) — owns spend. Reviews a proposed supplier
  order, checks the supplier and the quantity against the live Dolibarr record, and
  signs or rejects it.
- **Analyst** (`analyst`) — investigates freely, reads every record, and cannot approve
  any mutation. The boundary is enforced by the server, not by the UI.

Secondary audience: a platform engineer or judge evaluating whether the integration
and the governance are real, who will read the build provenance and re-run the
verification script.

## Product Purpose

Synapse Nexus answers an operational question that spans two systems that were never
designed to talk to each other — Dolibarr (customers, products, stock, sales orders,
suppliers) and Gitea (support issues, comments, labels) — and, when a change is
warranted, carries that change through a signed human approval into the real vendor
API and then proves it landed.

Success means an operator can act on a cross-system answer without opening either
vendor's UI, and can defend that action later with a receipt that names the exact
records, the observed state, the approver, and the postcondition that was checked.

## Positioning

The integration is generated, not hand-maintained: the Synapse CLI scans the adapter
surface and the Synapse service hosts the resulting MCP servers, so the tool
catalogue is a build artifact with a recorded provenance and a server id rather than
a bespoke wrapper.

The governance is code, not prompt text: separate read and write credentials, an
HMAC-signed canonical payload that includes the observed pre-state, an expiry, a
role check, an idempotency key, and a mandatory re-fetch with specific
postconditions before a receipt is written.

A neighbouring product can copy the chat interface. It cannot truthfully copy "the
record was re-read after the write and the change was verified, and here is the
signature that authorised it" without building the same boundary.

## Operating Context

- **Night-shift instrumentation.** The console is used on a dark operations floor,
  often on a large display during a walkthrough, and on a laptop in a dim room. It is
  read at a glance, in a queue, under time pressure.
- **Two vendor systems stay independent.** No shared database, no copied business
  records, no sync job. Nexus holds only its own control-plane state: investigations,
  evidence, findings, approvals, executions, receipts, audit.
- **Evidence is the product surface.** Every claim an operator reads is backed by a
  record with a source system, a record id, a freshness state, and a provenance
  (`synapse_hosted_mcp` when it came through a Synapse-hosted server).
- **Approvals are deliberate.** A proposal expires in 15 minutes. Approving is a
  considered act, not a click-through; the interface should make the pre-state and
  the consequence legible before the button is reachable.
- **Failure is a first-class state.** `UNCONFIGURED`, `UNREACHABLE`, `UNAVAILABLE`,
  `STALE`, `TAMPERED`, `EXECUTION_FAILED` are shown plainly. Nothing is substituted
  to make a demo look complete.

## Capabilities and Constraints

Confirmed and running:

- four investigation workflows: `fulfilment`, `support_escalation`, `inventory`,
  `customer_360`;
- bounded execution: max tool calls, max seconds, max steps, max concurrency, max
  response bytes;
- deterministic intent classification and entity resolution, with an embedding
  assist for inconclusive paraphrases and an LLM that may refine but never invent
  identifiers;
- evidence freshness and fact classification (`SOURCE_FACT`, `DERIVED`,
  `MODEL_INTERPRETATION`, `HYPOTHESIS`, `RECOMMENDATION`, `APPROVED_ACTION`,
  `VERIFIED_OUTCOME`);
- durable, monotonic, replayable investigation events over SSE;
- two mutation types: `gitea.comment_issue` (operations manager / admin) and
  `dolibarr.create_supplier_order` (finance approver / operations manager / admin).

Constraints that shape the interface:

- The model never computes money, quantities, confidence, or approval decisions.
- Confidence is computed from evidence counts, never invented.
- A mutation cannot be initiated from the UI; it must be proposed from an
  investigation, then approved by a different role boundary.
- The hosted Synapse service must be able to reach the adapters. Locally it reaches
  `127.0.0.1:8121` / `:8122`; a remote deployment needs a reachable adapter URL.
- Seeded demo operators are shown on the sign-in screen for the demo build. They are
  not a production identity model.

## Brand Commitments

- Name: **Synapse Nexus**. Mark: `SN`. Product descriptor: "Operations console".
- The console's existing dark ground and amber signal are the incumbent identity and
  are preserved, not replaced.
- Voice: plain, specific, operational. It states what happened, what was read, what
  is missing, and what the operator can do. It does not hype, and it does not call
  itself intelligent.
- Terminology is fixed: *investigation, evidence, finding, correlation, proposal,
  approval, execution, postcondition, receipt*. Do not rename these for friendliness.

## Evidence on Hand

- Two recorded **hosted** Synapse builds: Dolibarr `BLD-27B6BF18BB` (9 tools, server
  `53aaa321-a0e7-441d-a648-eb23c1b8bb11`), Gitea `BLD-D2BE9E6C2D` (5 tools, server
  `6d230682-de3d-40b6-8c88-c2c5586af779`), both `SUCCEEDED`.
- Synapse account quota observed: 4/10 MCP servers used, 412 lines indexed.
- A verification harness that reports 46/46 checks against the **live** Dolibarr and
  Gitea (`scripts/verify_end_to_end.py`).
- Real records created in the two vendors by `scripts/seed_vendors.py`: customers
  *Apex Components* (`CU-APEX-001`) and *Northwind Fabrication* (`CU-NORTH-002`),
  supplier *Meridian Supply* (`SUPPLIER-MER-001`), products `SKU-ROTOR-01` (12 in
  stock vs reorder level 50) and `SKU-BEARING-02` (300 vs 120), sales order
  `SO2612-0001`, Gitea issues #1 and #2 labelled `cust:…` and `priority/…`.
- No customer logos, testimonials, press, benchmark numbers, or pricing exist. Future
  work must not fabricate them.

## Product Principles

1. **Show the receipt, not the claim.** Demonstrate the evidence ledger, the signature,
   and the verified postcondition rather than describing them.
2. **Every number has a source.** No metric appears without a record behind it; no
   state appears without the system that reported it.
3. **The boundary is visible.** The interface should make it obvious that a read path
   cannot write, that an analyst cannot approve, and that an approval expires.
4. **Calm under load.** Dense where the work is dense, quiet where the operator is
   deciding. Motion clarifies a state change; it never delays one.
5. **Truthful degradation.** A missing integration looks missing, and says what to set.

## Accessibility & Inclusion

- Body text and placeholders at 4.5:1 or better on the dark ground; large text at 3:1.
- Full keyboard operation: the investigation field, example prompts, navigation,
  approval decisions, and the evidence rows must all be reachable and operable.
- `prefers-reduced-motion` removes movement and keeps opacity/colour transitions.
- Status is never carried by colour alone; every state has a text label.
