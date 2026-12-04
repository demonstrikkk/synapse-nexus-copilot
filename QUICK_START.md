# Synapse Nexus — Quick Start

Two paths. Pick one.

- **A. See it working now** — the Dolibarr/Gitea stack is already installed in
  this workspace. Start it, seed it, run the console.
- **B. Point it at your own Dolibarr and Gitea** — set environment variables and
  restart. No code change.

---

## A. See it working now

The vendors are installed locally:

| Service | URL | Admin |
|---|---|---|
| Dolibarr 24.0.3 | http://127.0.0.1:8081 | `nexusadmin` / `NexusDesk!2026` |
| Gitea 28.4.0 | http://127.0.0.1:3000 | `nexus-admin` / `nexus-desk-2026` |
| MariaDB 11.4 | `127.0.0.1:3307` | `dolibarr` / `dolibarr-local-2026` |

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend; npm install; npm run build; cd ..
.\.venv\Scripts\python.exe scripts\seed_vendors.py
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:8000/ for the product page and
http://127.0.0.1:8000/console for the console.

Sign in:

| User | Password | Role |
|---|---|---|
| `maya.lin` | `ops-manager-2026` | `operations_manager` |
| `arjun.mehta` | `finance-2026` | `finance_approver` |
| `junior.analyst` | `analyst-2026` | `analyst` (cannot approve) |

### Questions that were verified end to end

1. `Why is the delivery for SO2612-0001 delayed, and is there an open support issue?`
2. `Escalate issue 1, the rotor order is still unresolved.`
3. `Which products are at risk of a stock shortage?`

### What to look at

- **Investigate** — ask one of the questions. The result shows evidence with
  freshness and provenance (`synapse_hosted_mcp`), findings classified by type,
  and proposed actions.
- **Approvals** — open a pending proposal. It shows the signed canonical payload,
  the pre-state read from the vendor, the expiry, and the required role.
- **Executions** — after approval, the postcondition checks and the receipt.
- **Integrations** — the recorded hosted builds, the Synapse server ids, the
  account quota, and the exact tools each server exposes.
- **Observability** — investigation, tool-call, and execution counters, plus the
  model invocations that actually ran.

---

## B. Point it at your own Dolibarr and Gitea

You need:

1. A reachable Dolibarr instance with the API module enabled.
2. A reachable Gitea instance with a repository for the issue desk.
3. **Two** Dolibarr API users: one read-only, one allowed to create supplier
   orders. Their API keys must differ.
4. **Two** Gitea tokens: one read-only, one allowed to comment on issues. Their
   tokens must differ.
5. A Synapse account and API key (for hosted MCP servers).

Put these in `.env.local` (copy `.env.example`):

```ini
NEXUS_MODE=live
SYNAPSE_JWT_SECRET=<random>
SYNAPSE_APPROVAL_SECRET=<different random>

DOLIBARR_BASE_URL=https://erp.example.com
DOLIBARR_API_KEY=<read user key>
DOLIBARR_WRITE_API_KEY=<write user key>

GITEA_BASE_URL=https://git.example.com
GITEA_TOKEN=<read token>
GITEA_WRITE_TOKEN=<write token>
GITEA_OWNER=<org or user>
GITEA_REPO=support

SYNAPSE_MCP_TRANSPORT=hosted
SYNAPSE_DOLIBARR_SERVER_ID=<server id from synapse build>
SYNAPSE_GITEA_SERVER_ID=<server id from synapse build>
```

Generate the two secrets with:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Then:

```powershell
.\.venv\Scripts\python.exe run.py
```

Open http://127.0.0.1:8000/console. The status chips must read **CONNECTED** for
Dolibarr and Gitea. If they read **UNCONFIGURED** or **UNREACHABLE**, the console
shows the exact reason — nothing is faked.

### Rebuild the MCP servers against your instances

The adapters define the contract, so the servers keep working as long as the
adapters do. Rebuild after changing an adapter:

```powershell
# hosted build through the real CLI and API key
cd integrations\dolibarr
synapse build --auto --all-endpoints --discover --base-url http://127.0.0.1:8121 `
  --server-name nexus-dolibarr
```

The same command shape works for `integrations\gitea` and `:8122`. Record the
printed server id in `.env.local`, or let the console's **Build on Synapse**
button record it for you.

For an offline fallback:

```powershell
synapse build --local --provider groq --model openai/gpt-oss-120b `
  --auto --all-endpoints --discover --base-url http://127.0.0.1:8121 `
  --server-name nexus-dolibarr
.\.venv\Scripts\python.exe scripts\patch_synapse_servers.py `
  integrations\dolibarr\synapse_auto_server.py http://127.0.0.1:8121
.\.venv\Scripts\python.exe scripts\sync_generated_tools.py
```

See [docs/SYNAPSE_BUILD.md](docs/SYNAPSE_BUILD.md) for both integrations.

---

## Verify

```powershell
.\.venv\Scripts\python.exe -m pytest -q                       # 88 passed
.\.venv\Scripts\python.exe scripts\secret_scan.py             # secret scan
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py       # live-stack checks
```

The end-to-end script exits non-zero and prints the tail of each service log if
any check fails. It copies the control database, so it never mutates the demo
state, and it removes the records it creates.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Status chip `UNCONFIGURED` | env var missing | fill `.env.local`, restart |
| Status chip `UNREACHABLE` | wrong URL, TLS, or network | check `DOLIBARR_BASE_URL` / `GITEA_BASE_URL` |
| `403` from Dolibarr | key belongs to the reader user | use `DOLIBARR_WRITE_API_KEY` for execution |
| `403` on execution | the write credential is missing or lacks permission | create the dedicated write user/token |
| `MCP error -32602` | argument type mismatch | the registry coerces to the generated tool schema; rebuild if the tool changed |
| `port already in use` | a previous run is still up | stop it, or run the script with different ports |
| MCP tool fails | hosted server or adapter not reachable | the investigation records `UNAVAILABLE` evidence; check `GET /api/nexus/integrations/{id}/mcp/server` |

---

## Where things live

| Path | What |
|---|---|
| `agent_orchestrator/` | control plane |
| `integrations/dolibarr/` | Dolibarr adapter + local MCP server fallback |
| `integrations/gitea/` | Gitea adapter + local MCP server fallback |
| `frontend/` | console (built to `frontend/dist`) |
| `scripts/seed_vendors.py` | idempotent demo data for both vendors |
| `scripts/verify_end_to_end.py` | full-path verification against the live stack |
| `archive/legacy_vendors/` | retired ERPNext/Zammad code |
| `docs/` | architecture, environment, provenance, status |
