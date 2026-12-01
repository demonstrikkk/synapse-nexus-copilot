# Synapse CLI Build Provenance

Every MCP server in this repository is produced by the **real Synapse CLI**
(`@2ndbrainlabs-ai/synapse-cli`), not hand-written. This document records exactly
how to reproduce the build, how the generated files are wired into the control
plane, and how to demonstrate a live re-discovery.

- CLI version used: `0.1.9`
- Inference: local one-shot build on Groq (`openai/gpt-oss-120b`)
- Legacy services: **zero** MCP code. They are plain FastAPI apps.

---

## 1. Install

```bash
npm install -g @2ndbrainlabs-ai/synapse-cli
synapse --version
```

Local builds need a provider key. Export one before building:

```bash
export GROQ_API_KEY=...          # or ANTHROPIC_API_KEY / OPENAI_API_KEY
```

---

## 2. Build the Auto-mode servers (Track 1 & 3)

Auto mode exposes each HTTP endpoint as an MCP tool through a passthrough runner.

```bash
# Orders ERP — 12 endpoints -> 12 tools
cd services/orders_erp
synapse build --local --provider groq --model openai/gpt-oss-120b \
  --auto --all-endpoints --base-url http://127.0.0.1:8101 \
  --server-name nexus-orders-erp --max-time 10

# Support Desk — 9 endpoints -> 9 tools
cd ../support_desk
synapse build --local --provider groq --model openai/gpt-oss-120b \
  --auto --all-endpoints --base-url http://127.0.0.1:8102 \
  --server-name pulse-support-desk --max-time 10
```

Outputs:

| File | Tools |
|---|---|
| `services/orders_erp/synapse_auto_server.py` | 12 |
| `services/support_desk/synapse_auto_server.py` | 9 |

Each generated server reads `ENDPOINT_BASE_URL`. `agent_orchestrator/mcp_hub.py`
injects the correct value at process start, so the same file works in tests,
local runs, and containers.

**Post-generation edits** (allowed by Synapse: *"Edit freely — you own this file"*):

- f-strings were made Python 3.11-safe (`BASE_URL` constant instead of nested quotes).
- A few tool names were aligned with the control plane's canonical vocabulary,
  e.g. `get_customer` → `get_customer_profile`, `get_ticket` → `get_ticket_details`.
- `list_orders` / `list_support_tickets` accept optional filters so the agent can
  scope calls to one shipment.

No endpoint or business logic was altered.

---

## 3. Build the Custom-mode composed tool (Track 2)

Custom mode composes small internal functions into **one** high-level tool instead
of exposing a dozen granular ones. The candidate functions live in
`synapse_custom/workflow_lib.py`.

```bash
cd synapse_custom
synapse build --local --provider groq --model openai/gpt-oss-120b \
  --custom --query "Compose ONE read-only high-level tool that resolves a delayed shipment: fetch the shipment and its orders, fetch linked support tickets and SLA policies, then return a consolidated dry-run SLA mitigation plan with per-order credit exposure. No mutations." \
  --max-time 12
```

Output: `synapse_custom/resolve_delayed_shipment_sla_plan_server.py`
(tool: `resolve_delayed_shipment_sla_plan`).

That single read-only tool is what the copilot calls during SLA analysis, and it
is the basis of the Track 2 "one composed call vs many granular calls" benchmark.

---

## 4. Live discovery demo (`synapse build --discover`)

`--discover` forces Synapse to rescan source instead of reusing the last build's
endpoint cache. `scripts/demo_discover.ps1` demonstrates the full Track 3 story
without touching the repository:

1. copies `services/orders_erp` to a temp directory,
2. runs a baseline `synapse build` (12 tools),
3. appends a brand-new `/carrier-performance` route,
4. runs `synapse build --discover`,
5. prints the regenerated tool list and asserts the new endpoint became a tool.

```powershell
$env:GROQ_API_KEY = "gsk_..."
powershell -ExecutionPolicy Bypass -File scripts/demo_discover.ps1 `
  -Provider groq -Model "openai/gpt-oss-120b"
```

Verified output: baseline **12 tools** → discovered **13 tools**, with
`carrier_performance` added. This is the "zero-rewrite live update" story: add an
endpoint to a legacy service, re-discover, and the agent gains a new capability
with no orchestration code change.

> Note: when a previously generated Auto server already exists in the folder,
> the local build writes the refreshed server as a sibling (`*_2.py`) rather than
> overwriting a user-editable file. Point your MCP client at the newest file, or
> keep one generated server per service folder as this repository does.

---

## 5. Generated artefacts committed to the repo

```
services/orders_erp/.synapse/discover/*.jsonl     # real Synapse session ledger
services/support_desk/.synapse/discover/*.jsonl
synapse_custom/.synapse/discover/*.jsonl
services/*/synapse_auto_server.py                 # Auto-mode servers
synapse_custom/resolve_delayed_shipment_sla_plan_server.py  # Custom-mode tool
services/*/.env.example                           # ENDPOINT_BASE_URL templates
```

Session ledgers contain the `session_open` / `file_scanned` / `session_done`
records emitted by the CLI, which is why the build is auditable.

---

## 6. Runtime wiring

`agent_orchestrator/mcp_hub.py`:

```python
SERVER_SCRIPTS = {
    "orders-auto":     services/orders_erp/synapse_auto_server.py,
    "support-auto":    services/support_desk/synapse_auto_server.py,
    "custom-sla-plan": synapse_custom/resolve_delayed_shipment_sla_plan_server.py,
    "smart-workflows": synapse_mcp/smart_workflow_server.py,   # approval-gated mutations
}
```

`smart-workflows` is the only server that can mutate. It is invoked exclusively
after HMAC-SHA256 signature verification, a verified-manager JWT, and expiry /
replay checks. The Synapse-generated Auto and Custom servers are read-only by
construction.

> Note: `/api/integrations/discover` inside the UI is a separate **governance
> registry** that lists FastAPI routes for approval. It does not generate MCP
> code. Code generation is done exclusively by the Synapse CLI commands above.
