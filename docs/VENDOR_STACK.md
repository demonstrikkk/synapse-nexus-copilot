# Vendor Stack — Synapse Nexus

Nexus runs against two independently developed applications. Neither vendor is
modified. Nexus talks to their official REST APIs through small read-only
adapters, and every write goes through the governance engine with a separate
write credential.

## Pinned versions (do not silently upgrade)

| System | Pinned version | Role | Local endpoint |
|---|---|---|---|
| Dolibarr | **24.0.3** | ERP / CRM: customers, suppliers, products, stock, sales orders, supplier orders | `http://127.0.0.1:8081` |
| Gitea | **28.4.0** | Engineering issue tracker: repositories, issues, labels, comments | `http://127.0.0.1:3000` |
| MariaDB | 11.4.14 | Dolibarr database only | `127.0.0.1:3307` |
| Synapse CLI | `@2ndbrainlabs-ai/synapse-cli` **0.1.9** | Builds and hosts the MCP servers | npm global |
| `mcp` (Python) | `1.30.0` (`>=1.0.0,<2.0.0`) | Generated servers import `mcp.server.fastmcp` | `.venv` |

An upgrade is a deliberate change with its own verification run. Nothing in the
product auto-upgrades a vendor or rewrites a pinned image.

> Dolibarr 24.0.4 exists upstream. This workspace deliberately stays on 24.0.3
> because that is the version the product was verified against. Moving to 24.0.4
> is a separate task that must re-run the adapters and the end-to-end verifier.

## Why these two systems

- **Dolibarr** holds the commercial truth: who bought what, stock on hand, which
  supplier sells a part and at what purchase price.
- **Gitea** is the engineering issue tracker, not a customer helpdesk. Support
  issues are linked to Dolibarr customers only when Gitea actually exposes a
  relationship: a `cust:<code>` label, or an explicit customer/order reference in
  the issue. A name mentioned in prose stays a *candidate* link and never becomes
  a verified correlation.

The cross-system value comes from joining those two truths without inventing a
third database. Nexus stores only control-plane metadata in SQLite; vendor
business records stay in the vendor databases.

## Credential separation

| Path | Credential | Can write? |
|---|---|---|
| Adapters (`:8121`, `:8122`) and every MCP read tool | Dolibarr `nexus-reader` API key / Gitea `nexus-read` token | No — writes are rejected with `403` |
| Governed execution | Dolibarr `nexus-writer` API key / Gitea `nexus-write` token | Yes, only after approval |

The read/write split is enforced by the clients (`read_only=True`) and asserted
by the end-to-end verifier.

## Adapter surface

Read-only HTTP adapters expose the exact vendor reads the MCP servers need:

| Adapter | Routes |
|---|---|
| `integrations/dolibarr` | `/health`, `/customers`, `/customers/{id}`, `/suppliers`, `/products`, `/products/{id}`, `/sales-orders`, `/sales-orders/{id}`, `/supplier-orders` |
| `integrations/gitea` | `/health`, `/issues`, `/issues/{number}`, `/issues/{number}/comments`, `/labels` |

The generated Synapse MCP servers wrap these routes. Nexus reaches them through
the hosted `@2ndbrainlabs-ai/synapse-mcp` bridge in production and through the
locally generated server only as an explicitly labelled fallback.

## Data direction

- Reads: investigation engine → capability registry → Synapse MCP server →
  read-only adapter → vendor REST API.
- Writes: approval → execution engine → vendor REST API with the write
  credential → re-fetch → postcondition verification → receipt.

A failed read is recorded as `UNAVAILABLE` evidence with the attempted transport
and tool identity. It is never replaced by a direct vendor read in
`strict_synapse` mode.

## Verification status

- Dolibarr REST adapter: **IMPLEMENTED AND VERIFIED** against 24.0.3 over real HTTP.
- Gitea REST adapter: **IMPLEMENTED AND VERIFIED** against 28.4.0 over real HTTP.
- Read credential rejected on write: **VERIFIED** by `scripts/verify_end_to_end.py`.
- Hosted MCP servers: Dolibarr `53aaa321-a0e7-441d-a648-eb23c1b8bb11` (9 tools),
  Gitea `6d230682-de3d-40b6-8c88-c2c5586af779` (5 tools), recorded in
  `synapse_builds` with `transport=hosted`.

See `docs/MIGRATION_LEDGER.md` for the complete status vocabulary and the
observed results.
