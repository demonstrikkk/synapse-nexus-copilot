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
| Live `--discover` update | `synapse build --auto --discover` | both builds used `--discover`; re-running adds any new adapter route as a tool; new capabilities land `PENDING_REVIEW` and must be enabled before invocation |
| Console | `frontend/` | production build served by the API; Playwright suite in `frontend/e2e/` |
| Change intelligence | `source_change_events` + `/api/nexus/changes/*` | deduplicated, ordered webhook ledger with deterministic graph impact |
| Ground-truth set | `docs/GROUND_TRUTH_QUESTIONS.md` | 30 cross-system questions with expected records, arithmetic and uncertainty rules; deterministic subset in `tests/test_ground_truth.py` |

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend; npm install; npm run build; npx playwright test; cd ..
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
| `pytest -q` | **117 passed** (4 warnings) |
| `scripts\secret_scan.py` | clean |
| `git diff --check` | clean |
| GitHub Actions | [run 47295564613](https://github.com/demonstrikkk/synapse-nexus-copilot/actions/runs/47295564613) passed backend + frontend |
| Synapse builds | Dolibarr 9 tools, Gitea 5 tools, both `SUCCEEDED`, both hosted |
| Frontend build | 44 modules, JS 277.57 kB / gzip 78.43 kB, CSS 39.19 kB / gzip 8.52 kB |
| Playwright | Chromium + Pixel 7: **15 passed, 1 skipped** |
| Audit/backup smoke | `verify_audit.py` → `intact=True`; backup integrity `ok` + SHA-256 sidecar |
| `scripts\check_sie.py` | models list, 1024-dim encode, chat completion, semantic assist |

The live end-to-end run (46/46) and council run (26/26) below were observed
before the P0–P2 hardening. The hardened commit is being re-verified against the
pinned live vendors; `docs/MIGRATION_LEDGER.md` records the exact state.

| Live result (pre-hardening baseline) | Result |
|---|---|
| `scripts\verify_end_to_end.py` | 46/46 checks passed |
| Live evidence provenance | `synapse_hosted_mcp` on every row, all `CURRENT` |
| Governed executions | Gitea comment (3/3 postconditions), Dolibarr supplier order (5/5) |

## Honest limitations

1. **The hosted runner reaches the adapters over localhost.** The Synapse service
   must be able to call `http://127.0.0.1:8121` / `:8122` from this machine. That
   works here; a remote deployment needs a publicly reachable adapter URL.
2. **Browser verification now has a scripted suite.** `frontend/e2e/nexus.spec.ts`
   drives the production build under Chromium and Pixel 7 against a mocked API,
   covering sign-in, investigation, approval, change timeline, relationships,
   keyboard order and the mobile drawer. It is not a live-vendor browser run.
3. **Demo users and credentials are seeded** and shown on the sign-in screen.
   Remove before a real deployment.
4. **Rotate the API keys** used during development (Synapse, Groq, SIE).
5. **Single-tenant, plain HTTP locally.** The app ships an in-process rate
   limiter and a tamper-evident audit chain, but TLS, gateway quotas and tenant
   isolation are deployment responsibilities. See `docs/OPERATIONS.md` and
   `docs/SECURITY_AND_COMPLIANCE.md`.
