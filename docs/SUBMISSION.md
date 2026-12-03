# Submission Map — Track 3 (copilot across two systems)

Track 3 asks for two MCP servers, an agent that answers questions requiring both
systems, and a demo with at least two cross-system questions plus a live
`synapse build --discover` update.

## Deliverables

| Requirement | Where it is | Evidence |
|---|---|---|
| Two independently developed applications | Dolibarr 24.0.3 (ERP/CRM) and Gitea 28.4.0 (issue desk) | neither was modified; Nexus talks to their official REST APIs |
| MCP server for system 1 | Synapse **hosted** server `53aaa321-a0e7-441d-a648-eb23c1b8bb11` | build `BLD-27B6BF18BB`, 9 tools, `transport=hosted` |
| MCP server for system 2 | Synapse **hosted** server `6d230682-de3d-40b6-8c88-c2c5586af779` | build `BLD-D2BE9E6C2D`, 5 tools, `transport=hosted` |
| Agent spanning both systems | `agent_orchestrator/orchestration/investigation_engine.py` | four workflows, evidence-linked findings, bounded loop |
| Cross-system question 1 | fulfilment: sales order + lines + stock + linked issues | executed end to end against the live vendors |
| Cross-system question 2 | support escalation: issue + linked Dolibarr order records | executed end to end against the live vendors |
| Cross-system question 3 | inventory: stock vs reorder level → supplier order | executed, approved, created in Dolibarr, verified |
| Governance | `agent_orchestrator/governance/approval.py` | signed approval → execute → re-fetch → postcondition → receipt |
| Live `--discover` update | `synapse build --auto --discover` | both builds used `--discover`; re-running adds any new adapter route as a tool |
| Console | `frontend/` | production build served by the API, rendered in a headless browser |

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend; npm install; npm run build; cd ..
.\.venv\Scripts\python.exe scripts\seed_vendors.py
.\.venv\Scripts\python.exe scripts\verify_end_to_end.py
```

Exit code `0` means all 46 checks passed. `--keep` leaves the stack running at
http://127.0.0.1:8010.

## Evidence that the servers are Synapse-generated

- `docs/SYNAPSE_BUILD.md` records the exact CLI invocations and versions.
- `integrations/*/.synapse/` holds the CLI's session ledgers.
- The control DB records each build (`synapse_builds`, with `transport` and
  `server_id` in `metadata_json`) and every tool with its JSON Schema
  (`generated_tools`, `server_path="synapse://<id>"`).
- Investigation evidence carries `provenance = "synapse_hosted_mcp"`, which only
  the hosted Synapse server path can produce. The verifier asserts it.
- `GET /api/nexus/integrations/{id}/mcp/server` returns the live tool list from
  the hosted server; `mcp/call` executes a real tool and returns real vendor rows.
- `synapse info` reports the account state: 4/10 MCP servers used, 412 lines
  indexed.

## Verified numbers (this machine, 2026-12-04)

| Check | Result |
|---|---|
| `pytest -q` | 47 passed |
| `scripts\verify_end_to_end.py` | 46/46 checks passed |
| Synapse builds | Dolibarr 9 tools, Gitea 5 tools, both `SUCCEEDED`, both hosted |
| Live evidence provenance | `synapse_hosted_mcp` on every row, all `CURRENT` |
| Governed executions | Gitea comment (3/3 postconditions), Dolibarr supplier order (5/5) |
| Frontend build | 40 modules, JS 236.75 kB, CSS 36.06 kB |
| `scripts\check_sie.py` | models list, 1024-dim encode, chat completion, semantic assist |

## Honest limitations

1. **The hosted runner reaches the adapters over localhost.** The Synapse service
   must be able to call `http://127.0.0.1:8121` / `:8122` from this machine. That
   works here; a remote deployment needs a publicly reachable adapter URL.
2. **Browser verification is render-level.** The built console is loaded in a
   headless browser and asserted; Playwright is not installed, so there is no
   scripted click-through suite.
3. **Demo users and credentials are seeded** and shown on the sign-in screen.
   Remove before a real deployment.
4. **Rotate the API keys** used during development (Synapse, Groq, SIE).
5. **Single-tenant, plain HTTP locally.** No tenant isolation, no TLS, no rate
   limiting. See `docs/SECURITY_AND_COMPLIANCE.md` §8.
