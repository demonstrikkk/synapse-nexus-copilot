# Environment Configuration

Synapse Nexus reads configuration from the process environment. For local
development it also loads, in this order:

1. `.env.local` (gitignored — this is where local secrets live)
2. `.env` (gitignored)
3. the real process environment (always wins)

The loader lives in `agent_orchestrator/config.py` (`_load_env_files`) and is
dependency-free. A value already present in the process environment is never
overwritten.

> **Never commit `.env.local` or `.env`.** Both are listed in `.gitignore`.
> The keys currently in `.env.local` are demo keys and are expected to be
> rotated after the demo.

## Variables

### Core

| Variable | Purpose |
|---|---|
| `NEXUS_MODE` | `live` (default) or `degraded` |
| `NEXUS_ENV` | `development` (default), `test`, `staging`, `production`. `NEXUS_DEMO_SEED=true` is refused outside development/test |
| `NEXUS_DEMO_SEED` | Seed the three demo operators. Demo-only; never enable in production |
| `NEXUS_INVESTIGATION_MODE` | `auto`, `strict_synapse` (default when `NEXUS_MODE=live`), or `diagnostic_direct` |
| `NEXUS_ALLOW_DEGRADED` | Allow the API to start when a dependency is missing (default `true`) |
| `SYNAPSE_JWT_SECRET` | Signs login JWTs. `python -c "import secrets;print(secrets.token_urlsafe(48))"` |
| `SYNAPSE_APPROVAL_SECRET` | HMAC key for approval records. Generate separately from the JWT secret |
| `SYNAPSE_CONTROL_DB_PATH` | Optional control-plane SQLite path; blank uses `data/synapse_control.db` |
| `NEXUS_RATE_LIMIT_PER_MINUTE` | In-process sliding-window limit per client + credential hash. Default `300`; `0` disables |
| `NEXUS_WEBHOOK_SECRET` | Shared secret for `POST /api/nexus/changes/ingest`. Unset means the route returns `503` |
| `NEXUS_COUNCIL_ENABLED` | Enables the opt-in council routes. Default `false` |
| `NEXUS_MAX_TOOL_CALLS` | Investigation tool-call budget (default 12) |
| `NEXUS_MAX_INVESTIGATION_SECONDS` | Wall-clock budget (default 90) |
| `NEXUS_MAX_STEPS` | Step budget (default 10) |
| `NEXUS_MAX_CONCURRENT_CALLS` | Parallel capability calls (default 3) |
| `NEXUS_MAX_RESPONSE_BYTES` | Per-response size cap (default 2 MB) |

### Dolibarr (ERP/CRM)

| Variable | Purpose |
|---|---|
| `DOLIBARR_BASE_URL` | e.g. `http://127.0.0.1:8081` |
| `DOLIBARR_API_KEY` | **read-only** API key (`DOLAPIKEY` header) |
| `DOLIBARR_WRITE_API_KEY` | dedicated write key; must differ from the read key |
| `DOLIBARR_TIMEOUT_SECONDS` | default 20 |
| `DOLIBARR_PAGE_SIZE` | default 50 |
| `DOLIBARR_VERIFY_TLS` | default `1` |

### Gitea (issue desk)

| Variable | Purpose |
|---|---|
| `GITEA_BASE_URL` | e.g. `http://127.0.0.1:3000` |
| `GITEA_TOKEN` | **read-only** token |
| `GITEA_WRITE_TOKEN` | dedicated write token; must differ from the read token |
| `GITEA_OWNER` | org or user that owns the repo |
| `GITEA_REPO` | repository name, e.g. `support` |

### Synapse

| Variable | Purpose |
|---|---|
| `SYNAPSE_CLI_PATH` | optional explicit path; otherwise found on `PATH` |
| `SYNAPSE_API_KEY` | hosted key (normally already stored by `synapse config`) |
| `SYNAPSE_MCP_TRANSPORT` | `auto` (default), `hosted`, or `local` |
| `SYNAPSE_DOLIBARR_SERVER_ID` | hosted server id for Dolibarr |
| `SYNAPSE_GITEA_SERVER_ID` | hosted server id for Gitea |
| `SYNAPSE_MCP_PACKAGE` | bridge package (default `@2ndbrainlabs-ai/synapse-mcp`) |
| `SYNAPSE_MCP_CONNECT_TIMEOUT_SECONDS` | bridge startup timeout (default 180) |
| `SYNAPSE_PROVIDER` | `groq` for local Synapse builds |
| `SYNAPSE_MODEL` | model passed to `synapse build --model` |
| `SYNAPSE_LLM_BASE_URL` / `SYNAPSE_LLM_API_KEY` | endpoint/key for local Synapse builds |
| `SYNAPSE_DOLIBARR_PROJECT_DIR` / `SYNAPSE_GITEA_PROJECT_DIR` | where builds run (default `integrations/<name>`) |

### Models

| Variable | Purpose |
|---|---|
| `LLM_PROVIDER` | `openai` (Groq and SIE are OpenAI-compatible) or `none` |
| `LLM_BASE_URL` | `https://api.groq.com/openai/v1` for Groq |
| `LLM_API_KEY` | Groq key |
| `LLM_MODEL` | e.g. `openai/gpt-oss-120b` |
| `LLM_TIMEOUT_SECONDS` | default 45 |
| `LLM_MAX_OUTPUT_TOKENS` | default 2048 |
| `LLM_FALLBACK_PROVIDER` | second provider, tried only when the primary fails |
| `LLM_FALLBACK_BASE_URL` | e.g. `https://api.superlinked.com/v1` |
| `LLM_FALLBACK_API_KEY` | SIE key |
| `LLM_FALLBACK_MODEL` | e.g. `deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| `LLM_FALLBACK_TIMEOUT_SECONDS` | default 60 |

### Superlinked SIE (embeddings)

| Variable | Purpose |
|---|---|
| `SIE_API_KEY` | SIE key (`sk-sie-…`) |
| `SIE_BASE_URL` | default `https://api.superlinked.com` |
| `SIE_ENCODE_MODEL` | default `BAAI/bge-m3` (1024 dims) |
| `SIE_TIMEOUT_SECONDS` | default 120 |

The Python SDK (`sie-sdk`) needs Python 3.12+. Nexus calls the HTTP API
directly, so it works on the project's Python 3.11 runtime with no extra
dependency.

## Why two credential sets

The read clients (`DolibarrClient(read_only=True)`, `GiteaClient(read_only=True)`)
refuse to write before any network call. Mutations only run through the
`ExecutionEngine`, which builds a separate client from the write credentials.
`require_dolibarr_write()` / `require_gitea_write()` reject a write credential
that equals the read credential.

This is verified live: `scripts/verify_end_to_end.py` asserts that the read key
is rejected with `403` when used for a write.

## How the three model roles are used

| Role | Who | What it is allowed to decide |
|---|---|---|
| Classification | Groq `gpt-oss-120b` (primary), SIE `DeepSeek-V4.1-Flash` (fallback) | Intent label, objective, missing information. Never identifiers |
| Narrative | Groq (primary), SIE (fallback) | Two-to-four-sentence summary with cited evidence ids. Never numbers or outcomes |
| Semantic assist | SIE `BAAI/bge-m3` | Intent label only, and only when the keyword baseline is inconclusive |

The deterministic classifier in `intelligence/intent.py` is the baseline in every
case. If every provider is down, the product still classifies, investigates,
proposes, approves, executes, and verifies — it just writes a shorter summary.

## Verify the model paths

```powershell
# configuration is loaded
.\.venv\Scripts\python.exe -c "from agent_orchestrator.config import get_settings; s=get_settings(); print(s.llm.enabled, s.llm.model, '|', s.llm_fallback.enabled, s.llm_fallback.model, '|', s.sie.enabled, s.sie.encode_model)"

# live Groq + live SIE (models, embeddings, chat fallback, semantic intent assist)
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe scripts\check_sie.py
```

`check_sie.py` prints one line per endpoint and exits non-zero on a failure. It
honours the documented `Retry-After` on `429`/`503` cold starts.

## Verify the Synapse build path

Hosted build (the production path — needs the adapters running):

```powershell
cd integrations\dolibarr
synapse build --auto --all-endpoints --discover `
  --base-url http://127.0.0.1:8121 --server-name nexus-dolibarr
```

Local fallback:

```powershell
synapse build --local --provider groq --model openai/gpt-oss-120b `
  --auto --all-endpoints --discover --base-url http://127.0.0.1:8121 `
  --server-name nexus-dolibarr
```

The generated `synapse_auto_server.py` targets `mcp` 1.x. `requirements.txt`
pins `mcp>=1.0.0,<2.0.0` because `mcp` 2.x renamed `FastMCP` to `MCPServer`.

After a local build, re-apply the query-parameter patch and refresh the recorded
tool contracts:

```powershell
.\.venv\Scripts\python.exe scripts\patch_synapse_servers.py `
  integrations\dolibarr\synapse_auto_server.py http://127.0.0.1:8121
.\.venv\Scripts\python.exe scripts\sync_generated_tools.py
```

Build metadata is stored with provider keys redacted (`redact_argv` in
`agent_orchestrator/integrations/synapse_cli.py`).

## Verify the whole path

`scripts/verify_end_to_end.py` runs against the **live** stack: the real
Dolibarr and Gitea, the real hosted Synapse servers, the real Groq model. It
copies the control database, starts its own API on port 8010, reuses the
adapters on 8121/8122, and removes the records it creates.

```powershell
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py          # exit 0 on success
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py --keep   # leave the stack up
```

The detailed `/api/nexus/status` payload needs an operator token. The sign-in
screen uses the public, secret-free `GET /api/nexus/health` summary instead.

## Local stack used for verification

| Service | URL | Credential |
|---|---|---|
| Dolibarr 24.0.3 | http://127.0.0.1:8081 | `nexusadmin` / `NexusDesk!2026` |
| Gitea 28.4.0 | http://127.0.0.1:3000 | `nexus-admin` / `nexus-desk-2026` |
| MariaDB 11.4.14 | `127.0.0.1:3307` | `dolibarr` / `dolibarrpass` |
| Adapters | `:8121` (Dolibarr), `:8122` (Gitea) | read credentials only |
| API + console | `http://127.0.0.1:8000` (or `:8010` when 8000 is taken) | seeded users below |

Control-plane users (seeded in `data/synapse_control.db`):

| User | Password | Role |
|---|---|---|
| `maya.lin` | `ops-manager-2026` | `operations_manager` |
| `arjun.mehta` | `finance-2026` | `finance_approver` |
| `junior.analyst` | `analyst-2026` | `analyst` |

### Dolibarr bootstrap

A headless auto-install can finish with the API module disabled, the core
permission rows missing and no order-numbering model. The repository carries an
idempotent bootstrap that fixes all three and stores the API keys (Dolibarr
encrypts the key column, so it cannot be set over REST):

```powershell
docker cp scripts/vendor_bootstrap_dolibarr.php nexus-dolibarr:/tmp/bootstrap.php
docker exec -e NEXUS_READ_KEY=$env:DOLIBARR_API_KEY `
  -e NEXUS_WRITE_KEY=$env:DOLIBARR_WRITE_API_KEY `
  nexus-dolibarr php /tmp/bootstrap.php
```

### Gitea bootstrap

```powershell
docker exec -u git nexus-gitea gitea admin user create --username nexus-admin `
  --password '<password>' --email admin@nexus.local --admin --must-change-password=false
docker exec -u git nexus-gitea gitea admin user generate-access-token `
  -u nexus-admin -t nexus-read --scopes "read:issue,read:repository,read:user" --raw
docker exec -u git nexus-gitea gitea admin user generate-access-token `
  -u nexus-admin -t nexus-write `
  --scopes "write:issue,read:issue,read:repository,read:user,write:repository" --raw
```

Then create the `nexus-admin/support` repository with the write token and run
`scripts/seed_vendors.py`.

## What is not configured here

The local workspace has the hosted Synapse servers, both vendor instances, both
credential pairs, Groq and SIE live. `GET /api/nexus/health` reports whether each
dependency is reachable; `GET /api/nexus/status` adds configuration and counts
for a signed-in operator. Neither endpoint invents a status.
