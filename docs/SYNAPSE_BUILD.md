# Synapse CLI Build Provenance

Every MCP server used by the product is built by the **real Synapse CLI**
(`@2ndbrainlabs-ai/synapse-cli`, version `0.1.9`). Nothing in the product path is
a hand-written MCP server.

- CLI version: `0.1.9`
- Mode: **auto** (`--auto --all-endpoints --discover`)
- Transport: **hosted** — the servers live in the Synapse account and are reached
  through `@2ndbrainlabs-ai/synapse-mcp` with the Synapse API key
- Build inference: Groq `openai/gpt-oss-120b` (the CLI provider is set globally
  with `synapse model set groq --model openai/gpt-oss-120b --save-key … --global`)
- Recorded hosted servers:

| Integration | Server id | Tools | Build |
|---|---|---|---|
| Dolibarr | `53aaa321-a0e7-441d-a648-eb23c1b8bb11` | 12 | `BLD-27B6BF18BB` |
| Gitea | `6d230682-de3d-40b6-8c88-c2c5586af779` | 5 | `BLD-D2BE9E6C2D` |

`synapse info` reports the real account quota: **4 / 10 MCP servers used**,
**412 lines indexed**.

---

## 1. Why there are adapters

Dolibarr is a PHP application and Gitea is a Go application. The Synapse CLI
scans Python/FastAPI source, so neither can be scanned directly.

The integration surface is therefore a thin, typed, **strictly read-only**
FastAPI facade over each vendor's official REST API:

| Adapter | File | Port | Upstream |
|---|---|---|---|
| Dolibarr | `integrations/dolibarr/main.py` | 8121 | Dolibarr REST (`/api/index.php/...`) |
| Gitea | `integrations/gitea/main.py` | 8122 | Gitea REST (`/api/v1/...`) |

The adapters contain no business logic, no caching, and no writes. Every call
reaches the vendor API with the read credential. Writes never go through an
adapter: they go through the governed execution engine with the dedicated write
credential.

## 2. Build the hosted servers

Start the adapters first (they must answer `/openapi.json`):

```powershell
.\.venv\Scripts\python.exe -m uvicorn integrations.dolibarr.main:app --port 8121
.\.venv\Scripts\python.exe -m uvicorn integrations.gitea.main:app   --port 8122
```

Build each surface with the Synapse API key:

```powershell
cd integrations\dolibarr
synapse build --auto --all-endpoints --discover `
  --base-url http://127.0.0.1:8121 --server-name nexus-dolibarr

cd ..\gitea
synapse build --auto --all-endpoints --discover `
  --base-url http://127.0.0.1:8122 --server-name nexus-gitea
```

The CLI uploads the surface to the Synapse service and prints a server id and a
session id. Nexus records both in `synapse_builds.metadata_json`
(`transport="hosted"`, `server_id=…`) and records every discovered tool with its
JSON Schema in `generated_tools` (`server_path="synapse://<id>"`).

The console can do the same thing without a terminal: **Integrations → Build on
Synapse**. It calls `POST /api/nexus/integrations/{id}/discover` with
`local=false`, which runs the same CLI command and records the result.

### Verify a hosted server directly

```powershell
npx -y @2ndbrainlabs-ai/synapse-mcp
```

The bridge speaks MCP over stdio and reads the Synapse API key from the stored
CLI configuration. A `list_tools` call against the Dolibarr server returned the
nine tools below; `list_customers` returned the real Apex/Northwind rows.

## 3. Tools exposed by the hosted servers

```
dolibarr  health                       -
          list_customers               limit, search
          get_customer                 customer_id
          list_products                limit, search
          get_product                  product_id
          list_sales_orders            limit, status, customer
          get_sales_order              order_id
          list_suppliers               limit, search
          list_supplier_orders         supplier_id, limit
          stock_risk                   limit
          get_product_purchase_prices  product_id
          get_supplier_products        supplier_id, limit
gitea     health                       -
          list_issues                  state, label, limit
          get_issue                    number
          list_comments                number
          list_labels                  -
```

The generated schema types path parameters as strings. The capability registry
coerces arguments to the declared type at the MCP boundary, so an integer
`order_id` is sent as `"1"` and the hosted tool accepts it.

## 4. Local fallback

If the Synapse service is unreachable, `SYNAPSE_MCP_TRANSPORT=auto` falls back to
the locally generated server. Build it with:

```powershell
cd integrations\dolibarr
synapse build --local --provider groq --model openai/gpt-oss-120b `
  --auto --all-endpoints --discover --base-url http://127.0.0.1:8121 `
  --server-name nexus-dolibarr
```

Outputs:

| File | Tools |
|---|---|
| `integrations/dolibarr/synapse_auto_server.py` | 9 |
| `integrations/gitea/synapse_auto_server.py` | 5 |

Each generated server reads `ENDPOINT_BASE_URL`; the control plane injects it
when it starts the server, so the same file works in tests, locally, and in a
container.

### Post-generation patch (required for local servers)

Synapse 0.1.9's auto generator keeps only **path** parameters and drops the
adapter's **query** parameters. A tool like `list_sales_orders` would be
generated without `customer`, `status`, or `limit`, which makes it useless for a
scoped investigation.

Synapse states that the generated file is yours to edit. The patch is applied
deterministically from the live OpenAPI schema:

```powershell
.\.venv\Scripts\python.exe scripts\patch_synapse_servers.py `
  integrations\dolibarr\synapse_auto_server.py http://127.0.0.1:8121
.\.venv\Scripts\python.exe scripts\patch_synapse_servers.py `
  integrations\gitea\synapse_auto_server.py http://127.0.0.1:8122
```

The script does not invent endpoints or tools. It re-adds the declared query
parameters to the existing signatures, forwards them as `params=`, and fixes
f-string quoting that the generator emits for Python 3.12+.

## 5. Refresh the recorded tool contracts

`synapse build` records the tools it discovered. After patching a local server,
re-read the contracts:

```powershell
.\.venv\Scripts\python.exe scripts\sync_generated_tools.py
```

This starts each latest `SUCCEEDED` local server over stdio, calls `list_tools`,
and rewrites the recorded rows for that build. It builds nothing and edits no
files.

## 6. Runtime wiring

`agent_orchestrator/orchestration/capabilities.py` defines the canonical
capability registry (the only path to an external system). `Runtime` resolves an
`MCPServerSpec` per integration:

- **hosted** — `transport="hosted"`, `server_id` from the latest build or
  `SYNAPSE_DOLIBARR_SERVER_ID` / `SYNAPSE_GITEA_SERVER_ID`;
- **local** — `transport="local"`, the generated server file.

The MCP hub owns one long-lived stdio session per server with a single owner
task, so concurrent investigations share the bridge safely and shutdown is
deterministic.

A failing MCP call raises `CapabilityError` and records `UNAVAILABLE` evidence;
there is no silent fallback to the direct adapter inside the chosen transport.

`scripts/verify_end_to_end.py` asserts that investigation evidence carries
`provenance=synapse_hosted_mcp` when the hosted transport is configured.

## 7. Rejected artefact

An earlier custom-mode build (`archive/legacy_vendors/…/generated_rejected/`) was
rejected: it composed an invented high-level tool instead of exposing the real
surface, and it could not be verified. The product uses the auto track only.
