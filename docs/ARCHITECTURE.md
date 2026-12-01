# Architecture Deep Dive

## 1. Layered Responsibility Boundaries
- **Legacy Systems (`services/orders_erp/`, `services/support_desk/`)**: Untouched FastAPI + SQLite services owning their domain tables (`orders_erp.db` and `support_desk.db`).
- **MCP Integration Layer (`synapse_mcp/`)**: Three Python `MCPServer` processes communicating over `stdio` JSON-RPC 2.0.
- **Persistent MCP Connection Manager (`agent_orchestrator/mcp_hub.py`)**: Maintains long-lived `ClientSession`s, caches `list_tools()`, serializes concurrent calls per server with `asyncio.Lock`, recovers crashed transports, and enforces `CLOSED` / `OPEN` / `HALF_OPEN` circuit breakers.
- **Bounded Multi-Agent & Deterministic Intelligence (`multi_agent.py`, `intelligence.py`, `copilot.py`)**: Specialist agents gather read-only evidence concurrently; deterministic code computes SLA exposure and `0.35D + 0.25S + 0.20C + 0.20T` risk indicators.
- **Proactive Automation Watchdog (`automation.py`)**: Zero-LLM deterministic sweep that detects exceptions and stages signed `PENDING_APPROVAL` plans without executing unapproved writes.
- **Synapse Control Plane DB (`control_db.py`)**: SQLite WAL database persisting `users`, `integrations`, `candidate_routes`, `investigations`, `findings`, `evidence_records`, `approvals`, `workflow_executions`, `execution_events`, and `audit_events`.
