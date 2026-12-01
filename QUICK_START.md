# Synapse Nexus — Quick Start

**Status:** working, tested end to end (`pytest tests/test_end_to_end.py` → 8 passed).

This is the short path. For the narrative demo, see
[docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md); for how the MCP servers were generated,
see [docs/SYNAPSE_BUILD.md](docs/SYNAPSE_BUILD.md).

---

## 1. Prerequisites

- Python 3.11+
- Node.js 20+ (only if you want to rebuild the UI or re-run the Synapse CLI)
- Optional: `GROQ_API_KEY` for LLM-assisted summaries. Everything that matters
  (routing, risk math, evidence, approvals) is deterministic and runs without it.

```bash
pip install -r requirements.txt
```

## 2. Start everything

```bash
python run.py
```

| Service | URL |
|---|---|
| Mission Control UI + orchestrator | http://127.0.0.1:8000 |
| Nexus Orders ERP (legacy, no MCP code) | http://127.0.0.1:8101/docs |
| Pulse Support Desk (legacy, no MCP code) | http://127.0.0.1:8102/docs |

The SQLite databases are created and seeded automatically on first start.

## 3. Sign in

| User | Password | Role |
|---|---|---|
| `maya.lin` | `ops-manager-2026` | operations_manager (can approve) |
| `junior.analyst` | `analyst-2026` | analyst (read-only) |

## 4. Try these queries

Cross-system (uses both services):

- "Which customers are affected by delayed shipments, and have they raised a support ticket?"
- "What SLA credit exposure do we have for Strategic customers on delayed shipments?"

Single-system tasks:

- "Find items running low on stock and draft a supplier reorder plan"
- "Resolve delayed shipment SHP-9042: escalate open tickets and issue SLA credits"
- "Check Customer 360 for CUST-101"

Expected seeded numbers for the first query: 3 delayed shipments, 5 impacted
orders, 4 of 5 with linked tickets, 3 evidence records.

## 5. What happens on a mutating request

1. The composed read-only Synapse Custom tool produces a dry-run plan.
2. The control plane creates a `PENDING_APPROVAL` record signed with
   HMAC-SHA256, with an expiry and an idempotency key.
3. Nothing is written to the legacy systems yet.
4. A manager JWT approves → RBAC + signature + expiry checks → MCP mutation.
5. Stage 7 re-reads the affected tickets and verifies the postcondition.
6. A replay returns `ALREADY_EXECUTED_IDEMPOTENT`.

## 6. Verify

```bash
pytest -v tests/test_end_to_end.py
```

Covers: live SSE streaming and persistent MCP sessions, JWT RBAC, HMAC approval
and post-execution verification, signature tampering, mutation-boundary
idempotency, the N=15 composed-vs-granular benchmark, multi-agent coordination,
automation sweep auth, approval expiry, JWT-derived agent identity, and degraded
mode when one system is down.

## 7. Run the benchmark manually

```bash
curl -s -X POST http://127.0.0.1:8000/api/benchmark/compare \
  -H "Content-Type: application/json" \
  -d '{"shipment_id":"SHP-9042"}'
```

## 8. Regenerate the MCP servers with Synapse

```bash
npm install -g @2ndbrainlabs-ai/synapse-cli
# exact auto/custom commands: docs/SYNAPSE_BUILD.md
powershell -File scripts/demo_discover.ps1   # live `--discover` demo
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SYNAPSE_CONTROL_DB_PATH` | `data/synapse_control.db` | Control-plane state |
| `ORDERS_DB_PATH` | `data/orders_erp.db` | Orders ERP data |
| `SUPPORT_DB_PATH` | `data/support_desk.db` | Support Desk data |
| `ORDERS_API_URL` | `http://127.0.0.1:8101` | Orders ERP base URL |
| `SUPPORT_API_URL` | `http://127.0.0.1:8102` | Support Desk base URL |
| `SYNAPSE_SIGNING_SECRET` | dev default | JWT + HMAC signing key (set in production) |
| `GROQ_API_KEY` | unset | Optional LLM summaries |

## Troubleshooting

- **No LLM output:** expected without `GROQ_API_KEY`; routing is rule-based.
- **Port already in use:** stop stale `python` processes, or change the ports in
  `run.py` and `ORDERS_API_URL` / `SUPPORT_API_URL`.
- **SQLite locked:** WAL mode is enabled; close long-running manual connections.
