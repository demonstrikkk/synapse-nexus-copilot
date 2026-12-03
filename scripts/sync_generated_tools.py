"""Refresh the recorded tool contracts from the generated MCP servers.

``synapse build`` records the tools it discovered. The post-generation patch
(``scripts/patch_synapse_servers.py``) then re-adds the adapter's query
parameters, so the recorded JSON Schema drifts from what the server actually
accepts. The Integrations view reads those recorded schemas, which means a
stale row shows an incomplete parameter list.

This script starts each latest SUCCEEDED generated server over stdio, lists its
tools, and rewrites the recorded rows for that build. It does not build
anything, invent tools, or touch the generated files.

Usage:

    .\\.venv\\Scripts\\python.exe scripts\\sync_generated_tools.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_orchestrator.config import get_settings  # noqa: E402
from agent_orchestrator.integrations.mcp_hub import MCPHub, MCPHubError  # noqa: E402
from agent_orchestrator.persistence import repository  # noqa: E402

ADAPTER_URLS = {
    "dolibarr": lambda: get_settings().dolibarr_adapter_url,
    "gitea": lambda: get_settings().gitea_adapter_url,
}


def sync() -> int:
    hub = MCPHub()
    failures = 0
    try:
        for integration_id, adapter_url in ADAPTER_URLS.items():
            build = repository.get_latest_build(integration_id)
            if not build or build.get("status") != "SUCCEEDED" or not build.get("generated_path"):
                print(f"[skip] {integration_id}: no SUCCEEDED build with a generated server")
                continue
            server_path = build["generated_path"]
            if not Path(server_path).exists():
                print(f"[skip] {integration_id}: generated server missing at {server_path}")
                continue
            try:
                tools = hub.list_tools(server_path, env={"ENDPOINT_BASE_URL": adapter_url()}, timeout=90)
            except MCPHubError as exc:
                failures += 1
                print(f"[fail] {integration_id}: {exc}")
                continue
            repository.record_generated_tools(build["build_id"], server_path, tools)
            print(f"[sync] {integration_id} build {build['build_id']}: {len(tools)} tools")
            for tool in sorted(tools, key=lambda item: item.get("name", "")):
                schema = tool.get("inputSchema") or {}
                params = sorted((schema.get("properties") or {}).keys())
                print(f"        {tool.get('name'):<28} {', '.join(params) or '-'}")
    finally:
        hub.close_all()
    return 1 if failures else 0


if __name__ == "__main__":
    code = sync()
    print(json.dumps({"synced": code == 0}, indent=2))
    raise SystemExit(code)
