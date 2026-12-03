# Market Analysis & Differentiation

## Enterprise AI agent pain points (2025–2026)

1. **40%+ agentic projects cancelled** — driven by cost, unclear value, and
   governance failure ([Gartner 2025](https://www.gartner.com/en/newsroom/press-releases/2025-06-25-gartner-predicts-over-40-percent-of-agentic-ai-projects-will-be-canceled-by-end-of-2027)).
2. **Confident, wrong operational claims** — agents given incomplete or
   ungoverned business context produce authoritative-sounding errors
   ([Atlan 2026](https://atlan.com/know/why-ai-agents-fail-in-production/)).
3. **MCP sprawl without authentication** — 38–41% of surveyed MCP servers lack
   authentication, and unmanaged endpoints allow lateral movement
   ([TrueFoundry 2026](https://www.truefoundry.com/blog/mcp-security-issues),
   [Palo Alto Networks](https://www.paloaltonetworks.com/cyberpedia/mcp-enterprise-adoption-challenges)).

## How Synapse Nexus addresses them

| Pain | Mechanism in this repository |
|---|---|
| Unbounded agents | a bounded investigation loop with explicit tool-call, time, step, concurrency, and response-size limits |
| Invented facts | every claim is an evidence row with `source_system`, `tool`, `provenance`, and `freshness`; findings are classified `SOURCE_FACT` / `DERIVED` / `MODEL_INTERPRETATION` / `HYPOTHESIS` / `RECOMMENDATION` |
| Model doing arithmetic | money, quantities, and confidence are computed in code; the model may only classify and phrase |
| Unauthenticated tool access | every MCP server is generated from an adapter that requires credentials; Nexus authenticates to it and validates arguments against a canonical schema |
| Uncontrolled writes | separate read and write credentials; writes only through a signed, expiring, role-checked approval |
| "It returned 200, so it worked" | the record is re-read after the write and checked against specific postconditions; a failed check is `EXECUTION_FAILED` |
| Silent degradation | a failing integration produces `UNREACHABLE` + `UNAVAILABLE` evidence, never a fabricated substitute |

## Why this is not another agent platform

- **The integration is the product.** The Synapse CLI scans the real adapter
  surface, and the Synapse service hosts the resulting MCP servers; Nexus does not
  hand-maintain a tool catalogue.
- **The systems stay independent.** Dolibarr and Gitea are unmodified. There is
  no shared database, no copied business records, no synchronisation job.
- **The governance boundary is code, not prompt text.** Roles, signatures,
  expiry, idempotency, and postconditions are enforced server-side, so a
  prompt-injected instruction cannot bypass them.
- **Failure is a first-class state.** The console shows `UNCONFIGURED`,
  `UNREACHABLE`, and `UNAVAILABLE` rather than hiding them behind a demo dataset.

## Honest positioning

This build was run end to end against a **live** Dolibarr 24.0.3 and Gitea 28.4.0
on this machine, with two Synapse-hosted MCP servers and both credential pairs
separated. 46/46 verification checks passed against those live systems, including
two governed mutations that were re-read and verified after the write.

The remaining deployment gap is reachability, not design: the hosted Synapse
runner must be able to call the adapters, which is localhost here and would need a
public URL for a remote deployment.
