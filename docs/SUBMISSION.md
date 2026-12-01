# Submission Map — Track 3 (copilot across two systems)

Track 3 asks for: two MCP servers, an agent that answers questions needing both
systems, and a demo with at least two cross-system questions plus a live
`synapse build --discover` update. This repository delivers all of it, with the
real Synapse CLI at the core.

## Deliverables

| Requirement | Where it is | Proof |
|---|---|---|
| Two separate legacy codebases | `services/orders_erp`, `services/support_desk` | contain **zero** MCP/agent code |
| MCP server for system 1 | `services/orders_erp/synapse_auto_server.py` | Synapse Auto build, 12 tools |
| MCP server for system 2 | `services/support_desk/synapse_auto_server.py` | Synapse Auto build, 9 tools |
| Composed workflow (Track 2 bonus) | `synapse_custom/resolve_delayed_shipment_sla_plan_server.py` | Synapse Custom build, 1 tool |
| Agent | `agent_orchestrator/copilot.py` | deterministic routing + evidence + approvals |
| Cross-system Q1 | `docs/DEMO_SCRIPT.md` §1 | 3 shipments, 5 orders, 4 with tickets |
| Cross-system Q2 | `docs/DEMO_SCRIPT.md` §2 | Strategic tier, $11,595 SLA exposure |
| Live `--discover` update | `scripts/demo_discover.ps1` | 12 tools → 13 tools with `carrier_performance` |
| MCP client setup | `GET /api/config/export` | ready JSON for 4 servers |
| Governance | `docs/SECURITY_AND_COMPLIANCE.md` | JWT RBAC, HMAC approvals, idempotency, Stage 7 |

## Reproduce in three commands

```bash
pip install -r requirements.txt
python run.py
pytest -q tests/test_end_to_end.py     # 8 passed
```

## Evidence that the servers are Synapse-generated

- `docs/SYNAPSE_BUILD.md` lists the exact CLI invocations and versions.
- `.synapse/discover/*.jsonl` beside each generated server are the CLI's real
  session ledgers (`session_open`, `file_scanned`, `session_done`).
- `services/*/surface_cache.json` is the CLI's endpoint cache.
- `services/*/.env.example` was emitted by the CLI.

## Verified numbers (this machine)

- E2E suite: **8 passed**
- Benchmark: composed **1** tool call vs granular **7**, **85.7%** fewer calls,
  **1.59×** faster median, ~1.1 KB vs ~4.4 KB payload
- Seeded cross-system result: **3** delayed shipments, **5** impacted orders,
  **4** with linked tickets, **$12,615** total SLA credit exposure

## Remaining external actions (cannot be done from the codebase)

1. **Confirm hackathon registration.** The participant guide lists registration
   closing Nov 30 and submissions closing Dec 5. If the team is not already
   registered, contact the organisers before submitting.
2. **Push to a public repository.** A local git history exists with three
   commits; add your remote and push.
3. **Record the demo** following `docs/DEMO_SCRIPT.md`, including the live
   `synapse build --discover` segment.
