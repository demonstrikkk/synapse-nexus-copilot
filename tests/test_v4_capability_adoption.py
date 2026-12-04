"""Capability adoption, build readiness and strict Synapse runtime tests."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from agent_orchestrator.config import DolibarrConfig, GiteaConfig, Settings, SynapseMCPConfig
from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.integrations import synapse_cli
from agent_orchestrator.integrations.mcp_hub import as_spec
from agent_orchestrator.integrations.synapse_cli import CommandResult, SynapseCLI
from agent_orchestrator.orchestration.capabilities import CapabilityRegistry, known_capability_ids
from agent_orchestrator.persistence import repository
from agent_orchestrator.runtime import Runtime

from .fakes import FakeDolibarr, FakeGitea, demo_store


class FakeHub:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def call_tool(self, server, tool_name, arguments=None, env=None, timeout=None):
        spec = as_spec(server, env)
        self.calls.append({"tool": tool_name, "server": spec.label})
        return self.responses.get(
            tool_name,
            {"isError": False, "content": [{"ok": True}], "structured": None},
        )


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    return tmp_path


def _record_hosted_build(server_id: str, tool_names) -> str:
    build_id = repository.record_synapse_build(
        integration_id="dolibarr",
        cli_version="0.1.9",
        mode="auto",
        provider="synapse-hosted",
        model="",
        project_dir="C:/tmp",
        server_name="nexus-dolibarr-cloud",
        status="SUCCEEDED",
        exit_code=0,
        generated_path=None,
        stdout="",
        stderr="",
        started_at="2026-12-04T10:00:00Z",
        finished_at="2026-12-04T10:00:05Z",
        metadata={
            "transport": "hosted",
            "server_id": server_id,
            "build_succeeded": True,
            "mcp_ready": True,
        },
    )
    repository.record_generated_tools(
        build_id,
        f"synapse://{server_id}",
        [{"name": name, "description": "", "inputSchema": {}} for name in tool_names],
    )
    return build_id


def _runtime(store, **overrides) -> Runtime:
    runtime = Runtime(
        Settings(
            mode="test",
            dolibarr=DolibarrConfig(base_url="http://dolibarr.test", api_key="k"),
            gitea=GiteaConfig(base_url="http://gitea.test", token="t", owner="nexus-admin", repo="support"),
            synapse_mcp=SynapseMCPConfig(transport="hosted", api_key="syn-test-key"),
            **overrides,
        )
    )
    runtime._dolibarr = FakeDolibarr(store)
    runtime._gitea = FakeGitea(store)
    return runtime


def test_new_discovered_tool_defaults_disabled_until_reviewed(db):
    adoption = repository.adopt_capabilities(
        integration_id="dolibarr",
        build_id="BLD-TEST",
        tools=[
            {"name": "list_customers", "description": "", "inputSchema": {}},
            {"name": "supplier_prices", "description": "Supplier prices", "inputSchema": {}},
        ],
        provenance="synapse_hosted_mcp",
        known_capability_ids=known_capability_ids(),
    )
    assert adoption["registry_version"] == 1
    assert adoption["disabled"] == ["dolibarr.supplier_prices"]

    rows = {row["capability_id"]: row for row in repository.list_capability_registry()}
    assert rows["dolibarr.list_customers"]["enabled"] is True
    assert rows["dolibarr.list_customers"]["review_status"] == "REVIEWED"
    assert rows["dolibarr.supplier_prices"]["enabled"] is False
    assert rows["dolibarr.supplier_prices"]["review_status"] == "PENDING_REVIEW"

    updated = repository.set_capability_review(
        "dolibarr.supplier_prices", enabled=True, reviewer="maya.lin"
    )
    assert updated["enabled"] is True
    assert updated["reviewed_by"] == "maya.lin"

    # A later refresh creates a new version but preserves the review decision.
    second = repository.adopt_capabilities(
        integration_id="dolibarr",
        build_id="BLD-TEST-2",
        tools=[
            {"name": "list_customers", "description": "", "inputSchema": {}},
            {"name": "supplier_prices", "description": "Supplier prices", "inputSchema": {}},
        ],
        provenance="synapse_hosted_mcp",
        known_capability_ids=known_capability_ids(),
    )
    assert second["registry_version"] == 2
    rows = {row["capability_id"]: row for row in repository.list_capability_registry()}
    assert rows["dolibarr.supplier_prices"]["enabled"] is True


def test_enabled_adopted_tool_becomes_invokable_without_editing_the_tool_list(db, monkeypatch):
    server_id = "11111111-2222-3333-4444-555555555555"
    _record_hosted_build(server_id, ["list_customers", "supplier_prices"])
    # The runtime adopts the build on first registry access; supplier_prices is
    # new, so it starts disabled.
    runtime = _runtime(demo_store())
    registry = runtime.registry()
    assert registry.get("dolibarr.supplier_prices") is None

    repository.set_capability_review("dolibarr.supplier_prices", enabled=True, reviewer="maya.lin")
    hub = FakeHub({"supplier_prices": {"isError": False, "content": [{"prices": [{"buy_price": 118.0}]}], "structured": None}})
    monkeypatch.setattr("agent_orchestrator.integrations.mcp_hub.get_hub", lambda: hub)
    runtime.invalidate_registry()

    registry = runtime.registry()
    capability = registry.get("dolibarr.supplier_prices")
    assert capability is not None
    assert capability.provenance == "synapse_hosted_mcp"
    result = asyncio.run(registry.invoke("dolibarr.supplier_prices", {"product_id": 1}))
    assert result.data == {"prices": [{"buy_price": 118.0}]}
    assert hub.calls[0]["tool"] == "supplier_prices"


def test_refresh_drops_removed_tools_and_keeps_the_other_integration(db):
    def tools(*names):
        return [{"name": name, "description": "", "inputSchema": {}} for name in names]

    repository.adopt_capabilities(
        integration_id="dolibarr",
        build_id="BLD-1",
        tools=tools("list_customers", "get_customer"),
        provenance="synapse_hosted_mcp",
        known_capability_ids=known_capability_ids(),
    )
    repository.adopt_capabilities(
        integration_id="gitea",
        build_id="BLD-2",
        tools=tools("list_issues"),
        provenance="synapse_hosted_mcp",
        known_capability_ids=known_capability_ids(),
    )
    third = repository.adopt_capabilities(
        integration_id="dolibarr",
        build_id="BLD-3",
        tools=tools("list_customers"),
        provenance="synapse_hosted_mcp",
        known_capability_ids=known_capability_ids(),
    )

    assert third["registry_version"] == 3
    assert third["removed"] == ["dolibarr.get_customer"]
    ids = {row["capability_id"] for row in repository.list_capability_registry()}
    assert "dolibarr.get_customer" not in ids
    assert "gitea.list_issues" in ids


def test_strict_synapse_removes_direct_capabilities(db, monkeypatch):
    server_id = "11111111-2222-3333-4444-555555555555"
    _record_hosted_build(server_id, ["list_customers"])
    monkeypatch.setattr(
        "agent_orchestrator.integrations.mcp_hub.get_hub", lambda: FakeHub()
    )
    runtime = _runtime(demo_store(), investigation_mode="strict_synapse")
    registry = runtime.registry()

    assert registry.get("dolibarr.list_customers").provenance == "synapse_hosted_mcp"
    assert registry.get("dolibarr.get_customer") is None
    assert registry.get("gitea.get_issue") is None
    assert registry.direct_backed == []


def test_investigation_records_the_registry_version_it_started_with(db):
    from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

    store = demo_store()
    registry = CapabilityRegistry(
        __import__("agent_orchestrator.orchestration.capabilities", fromlist=["build_capabilities"]).build_capabilities(
            FakeDolibarr(store), FakeGitea(store)
        ),
        version=7,
    )
    engine = InvestigationEngine(FakeDolibarr(store), FakeGitea(store), registry=registry)
    result = asyncio.run(engine.run("Why is the customer Apex Components delayed?", "maya.lin"))
    assert result["capability_registry_version"] == 7


def test_strict_mode_resolution_never_reaches_the_direct_adapter(db):
    from agent_orchestrator.orchestration.capabilities import build_capabilities
    from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

    store = demo_store()

    class ExplodingDolibarr(FakeDolibarr):
        def list_customers(self, *args, **kwargs):
            raise AssertionError("strict mode must not call the direct Dolibarr adapter")

        def get_customer(self, *args, **kwargs):
            raise AssertionError("strict mode must not call the direct Dolibarr adapter")

        def find_customer_by_code(self, *args, **kwargs):
            raise AssertionError("strict mode must not call the direct Dolibarr adapter")

        def product_suppliers(self, *args, **kwargs):
            raise AssertionError("strict mode must not call the direct Dolibarr adapter")

    # The registry has no MCP tools, so strict mode strips every direct
    # capability and the investigation has to stay truthful instead of
    # silently reading vendor data.
    registry = CapabilityRegistry(
        build_capabilities(ExplodingDolibarr(store), FakeGitea(store)),
        version=1,
    )
    registry.keep_only_mcp()
    engine = InvestigationEngine(
        ExplodingDolibarr(store),
        FakeGitea(store),
        registry=registry,
        read_mode="strict_synapse",
    )
    result = asyncio.run(engine.run("Why is the customer Apex Components delayed?", "maya.lin"))
    assert result["status"] == "NEEDS_CLARIFICATION"
    assert result["resolution"]["status"] == "NOT_FOUND"


def test_capability_reader_resolves_customers_through_capabilities_only(db):
    from agent_orchestrator.orchestration.capabilities import CapabilityReader, build_capabilities

    store = demo_store()
    registry = CapabilityRegistry(build_capabilities(FakeDolibarr(store), FakeGitea(store)))
    reader = CapabilityReader(registry)

    customer = reader.get_customer("2")
    assert customer["name"] == "Apex Components"
    assert reader.find_customer_by_code("CU-APEX-001")["id"] == 2
    assert [issue["number"] for issue in reader.list_issues(state="all")] == [1, 2]

    registry.unregister("dolibarr.list_customers")
    with pytest.raises(Exception):
        reader.list_customers(search="Apex")


def test_build_reports_mcp_not_ready_when_tool_discovery_fails(db, monkeypatch, tmp_path):
    server = tmp_path / "dolibarr_server.py"
    server.write_text("# generated\n", encoding="utf-8")

    def fake_run(argv, cwd=None, timeout=120, env=None):
        return CommandResult(argv=argv, exit_code=0, stdout="Build complete\n", stderr="", duration_ms=10.0)

    monkeypatch.setattr(synapse_cli, "_run", fake_run)
    monkeypatch.setattr(synapse_cli, "list_tools_with_error", lambda *args, **kwargs: ([], "local tool discovery failed: boom"))
    cli = SynapseCLI(
        __import__("agent_orchestrator.config", fromlist=["SynapseCLIConfig"]).SynapseCLIConfig(
            executable=str(Path(synapse_cli.__file__).resolve()),
            dolibarr_project_dir=str(tmp_path),
        )
    )
    result = cli.build(
        integration_id="dolibarr",
        project_dir=str(tmp_path),
        mode="auto",
        server_name="nexus-dolibarr",
        base_url="http://127.0.0.1:8121",
        local=True,
    )

    assert result["status"] == "MCP_NOT_READY"
    assert result["build_succeeded"] is True
    assert result["mcp_ready"] is False
    assert "boom" in result["tool_error"]
    assert result["capability_adoption"] is None

    latest = repository.get_latest_build("dolibarr")
    assert latest["status"] == "MCP_NOT_READY"
    assert latest["build_succeeded"] is True
    assert latest["mcp_ready"] is False
    assert "boom" in latest["tool_error"]
