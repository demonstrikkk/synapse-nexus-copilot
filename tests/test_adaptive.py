import asyncio

import pytest

from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.intelligence.intent import deterministic_classify
from agent_orchestrator.orchestration import adaptive
from agent_orchestrator.orchestration.capabilities import Capability, ToolResult
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

from .fakes import FakeDolibarr, demo_store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    return tmp_path


def _engine(store):
    return InvestigationEngine(FakeDolibarr(store, read_only=True), None)


def _descriptor(capability_id, **overrides):
    base = {
        "id": capability_id,
        "system": capability_id.split(".")[0],
        "title": overrides.pop("title", "Stock risk"),
        "description": overrides.pop("description", "Products below reorder level."),
        "read_only": True,
        "input_schema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
    }
    base.update(overrides)
    return base


def test_fulfilment_plan_names_required_and_optional_needs():
    plan = adaptive.build_plan({}, "fulfilment_investigation", max_tool_calls=8)

    keys = {gap["key"] for gap in plan["gaps"]}
    assert {"customer", "orders", "stock"} <= keys
    assert next(g for g in plan["gaps"] if g["key"] == "support")["required"] is False
    assert plan["budget"] == {"max_tool_calls": 8, "max_followups": adaptive.MAX_FOLLOWUPS, "used": 0}


def test_gap_is_satisfied_by_resolution_and_evidence():
    state = {
        "resolution": {"dolibarr_customer_id": 2},
        "evidence": [{"tool": "dolibarr.list_sales_orders", "retrieval_status": "CURRENT", "source_system": "dolibarr"}],
        "products": [{"ref": "SKU-ROTOR-01"}],
    }

    gaps = adaptive.detect_gaps(state, "fulfilment_investigation")

    assert [g["key"] for g in gaps] == ["support"]


def test_followups_prefer_discovered_and_respect_budget():
    gaps = [
        {"key": "risk_view", "keywords": ["stock", "risk"], "required": False},
        {"key": "stock", "keywords": ["stock"], "required": True},
    ]
    descriptors = [
        _descriptor("dolibarr.list_products", title="List products", description="stock"),
        _descriptor("dolibarr.stock_risk", title="Stock risk", description="stock shortage risk"),
    ]

    selected = adaptive.select_followups(descriptors, gaps, used=[], budget=1)

    assert len(selected) == 1
    assert selected[0]["capability"] == "dolibarr.stock_risk"
    assert selected[0]["discovered"] is True
    assert selected[0]["arguments"] == {"limit": 200}


def test_known_capability_is_not_used_for_optional_gap():
    gaps = [{"key": "risk_view", "keywords": ["stock", "risk"], "required": False}]
    descriptors = [_descriptor("dolibarr.list_products", description="stock")]

    assert adaptive.select_followups(descriptors, gaps, used=[]) == []


def test_contradiction_detects_conflicting_stock_reads():
    evidence = [
        {
            "evidence_id": "EV-1",
            "tool": "dolibarr.list_products",
            "retrieval_status": "CURRENT",
            "observed": {"observed": [{"ref": "SKU-ROTOR-01", "stock": 12}]},
        },
        {
            "evidence_id": "EV-2",
            "tool": "dolibarr.stock_risk",
            "retrieval_status": "CURRENT",
            "observed": {"observed": [{"ref": "SKU-ROTOR-01", "stock": 9}]},
        },
    ]

    conflicts = adaptive.detect_contradictions(evidence)

    assert len(conflicts) == 1
    assert conflicts[0]["key"] == "product:SKU-ROTOR-01:stock"
    assert set(conflicts[0]["evidence_ids"]) == {"EV-1", "EV-2"}


def test_adaptive_pass_invokes_discovered_capability_and_records_plan(db):
    store = demo_store()
    engine = _engine(store)
    calls = []

    def stock_risk(limit=200):
        calls.append(limit)
        return ToolResult(
            data={"products": [{"ref": "SKU-ROTOR-01", "stock": 12}], "count": 1},
            record_type="Product",
            record_id="stock:risk",
            provenance="synapse_hosted_mcp",
        )

    engine.registry.register(
        Capability(
            id="dolibarr.stock_risk",
            system="dolibarr",
            title="Stock risk",
            description="Products at or below their reorder level with a deterministic deficit.",
            input_schema={"type": "object", "properties": {"limit": {"type": "integer"}}},
            handler=stock_risk,
            provenance="synapse_hosted_mcp",
        )
    )

    state = {
        "investigation_id": "INV-ADAPT1",
        "query": "Which products are at risk of a stock shortage?",
        "actor": "maya.lin",
        "evidence": [],
        "steps": [],
        "findings": [],
        "limitations": [],
        "tool_calls": 0,
    }
    intent = deterministic_classify(state["query"])
    engine._begin(state["investigation_id"], state["query"], "2026-12-04T00:00:00Z")

    asyncio.run(engine._adaptive_pass(state, intent, None))

    assert calls == [200]
    assert state["plan"]["followups"][0]["capability"] == "dolibarr.stock_risk"
    assert any(f["finding_type"] == "adaptive_followup" for f in state["findings"])
    assert state["plan"]["contradictions"] == []
