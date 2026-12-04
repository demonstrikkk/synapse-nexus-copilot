import asyncio

import pytest

from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.evidence.model import load_evidence
from agent_orchestrator.orchestration.capabilities import Capability, ToolResult
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine
from agent_orchestrator.persistence import repository

from .fakes import FakeDolibarr, FakeGitea, demo_store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    return tmp_path


def _engine(store, *, gitea=True):
    dol = FakeDolibarr(store, read_only=True)
    gt = FakeGitea(store, read_only=True) if gitea else None
    return InvestigationEngine(dol, gt)


def test_fulfilment_investigation_collects_cross_system_evidence(db):
    store = demo_store()
    result = asyncio.run(
        _engine(store).run("Why is the customer Apex Components delayed?", "maya.lin")
    )

    assert result["intent"] == "fulfilment_investigation"
    assert result["status"] == "COMPLETED"
    assert result["confidence"] > 0
    assert result["resolution"]["dolibarr_customer_id"] == "2"
    assert any(f["fact_category"] == "SOURCE_FACT" for f in result["findings"])
    assert any(c["verified"] for c in result["correlations"])
    assert result["proposed_actions"], "a governed action should be proposed"
    action = result["proposed_actions"][0]
    assert action["action_type"] == "gitea.comment_issue"
    assert action["requires_approval"] is True

    persisted = load_evidence(result["investigation_id"])
    assert len(persisted) >= 4
    assert {e["source_system"] for e in persisted} == {"dolibarr", "gitea"}
    assert all(e["content_hash"] for e in persisted)


def test_ambiguous_customer_requires_clarification(db):
    store = demo_store()
    store["customers"].append(
        {
            "id": 5,
            "name": "Apex Components Limited",
            "code": "CU-APEX-002",
            "code_client": "CU-APEX-002",
            "code_fournisseur": "",
            "email": "finance@apex-ltd.example",
            "town": "Salem",
            "is_customer": True,
            "is_supplier": False,
            "updated_at": "2026-12-01T10:00:00Z",
        }
    )
    result = asyncio.run(
        _engine(store).run("Why is the customer Apex delayed?", "maya.lin")
    )
    assert result["status"] == "NEEDS_CLARIFICATION"
    assert result["clarification"]["candidates"]
    assert not result["proposed_actions"]


def test_investigation_still_works_without_gitea(db):
    store = demo_store()
    result = asyncio.run(
        _engine(store, gitea=False).run("Why is the customer Apex Components delayed?", "maya.lin")
    )
    assert result["status"] == "COMPLETED"
    assert result["evidence"]
    assert all(e["source_system"] == "dolibarr" for e in result["evidence"])


def test_inventory_investigation_proposes_supplier_order(db):
    store = demo_store()
    result = asyncio.run(
        _engine(store).run("Which products are at risk of a stock shortage?", "maya.lin")
    )
    assert result["intent"] == "inventory_procurement"
    assert result["status"] == "COMPLETED"
    assert result["proposed_actions"]
    action = result["proposed_actions"][0]
    assert action["action_type"] == "dolibarr.create_supplier_order"
    assert action["parameters"]["supplier_id"] == 4
    assert action["parameters"]["lines"][0]["product_ref"] == "SKU-ROTOR-01"


def test_discovered_stock_risk_capability_is_invoked_and_cited(db):
    store = demo_store()
    engine = _engine(store)
    calls = []

    def stock_risk(limit=200):
        calls.append(limit)
        return ToolResult(
            data={
                "products": [
                    {
                        "id": 1,
                        "ref": "SKU-ROTOR-01",
                        "label": "Rotor Assembly",
                        "stock": 12,
                        "reorder_level": 50,
                        "deficit": 38,
                        "severity": "CRITICAL",
                    }
                ],
                "count": 1,
            },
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
            input_schema={
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
                "required": [],
            },
            handler=stock_risk,
            provenance="synapse_hosted_mcp",
        )
    )

    result = asyncio.run(
        engine.run("Which products are at risk of a stock shortage?", "maya.lin")
    )

    assert calls == [200]
    assert any(
        e["tool"] == "dolibarr.stock_risk"
        and e["retrieval_status"] == "CURRENT"
        and e["provenance"] == "synapse_hosted_mcp"
        for e in result["evidence"]
    )
    assert any(f["finding_type"] == "discovered_stock_risk" for f in result["findings"])
    assert result["discovered_capabilities"][0]["capability"] == "dolibarr.stock_risk"


def test_customer_360_links_dolibarr_and_gitea(db):
    store = demo_store()
    result = asyncio.run(
        _engine(store).run("Give me a complete picture of the customer Apex Components", "maya.lin")
    )
    assert result["intent"] == "customer_360"
    assert result["status"] == "COMPLETED"
    assert result["resolution"]["dolibarr_customer_id"] == "2"
    assert any(f["finding_type"] == "service_risk" for f in result["findings"])


def test_inventory_never_invents_a_supplier_relationship(db):
    store = demo_store()
    # Product 1 is still short, but no product-to-supplier link exists. The
    # general supplier list must never be used as a fallback.
    store["purchase_prices"][1] = []
    result = asyncio.run(
        _engine(store).run("Which products are at risk of a stock shortage?", "maya.lin")
    )
    assert result["status"] == "COMPLETED"
    assert not result["proposed_actions"]
    assert any("no verified product-to-supplier relationship" in note for note in result["limitations"])


def test_issue_name_mention_is_a_candidate_not_a_verified_correlation(db):
    store = demo_store()
    # Same customer, but the issue carries no customer-code label and quotes no
    # Dolibarr order reference. Only a name mention remains.
    issue = store["issues"][0]
    issue["labels"] = ["desk", "priority/high"]
    issue["body"] = "Customer reports that their rotor order has not shipped."
    result = asyncio.run(
        _engine(store).run("Why is the customer Apex Components delayed?", "maya.lin")
    )
    correlation = next(c for c in result["correlations"] if c["right_record"] == "1")
    assert correlation["verified"] is False
    assert correlation["classification"] == "candidate"
    assert correlation["method"] == "text:customer_name_mentioned"
    assert result["verified_relationships"] == {"verified": 0, "total": 1}
    edges = repository.list_relationships(investigation_id=result["investigation_id"])
    assert edges and all(e["verification_status"] == "PENDING" for e in edges)
    # UNKNOWN freshness must be reported, not hidden inside confidence.
    assert "freshness" in result
    assert result["answer_reliability"]["status"] == "UNCALIBRATED"


def test_support_escalation_filters_to_the_named_customer(db):
    store = demo_store()
    # Issue 1 is the highest priority, but the operator asked about Northwind.
    result = asyncio.run(
        _engine(store).run("Investigate support escalation for Northwind Traders", "maya.lin")
    )
    assert result["intent"] == "support_escalation"
    assert result["proposed_actions"][0]["target_record"] == "2"
    assert "add the investigation findings" in result["recommendations"][0]["summary"].lower()


def test_failed_call_preserves_the_attempted_transport(db):
    store = demo_store()
    engine = InvestigationEngine(FakeDolibarr(store), FakeGitea(store))
    capability = engine.registry.get("gitea.list_issues")
    capability.provenance = "synapse_hosted_mcp"

    def boom(**kwargs):
        raise RuntimeError("gitea down")

    capability.handler = boom
    inv_id = "INV-PROVENANCE"
    engine._begin(inv_id, "probe", "2026-12-04T00:00:00Z")
    state = {
        "investigation_id": inv_id,
        "tool_calls": 0,
        "steps": [],
        "evidence": [],
        "limitations": [],
    }
    asyncio.run(engine._call(state, "gitea.list_issues", {"state": "open"}, None))

    failed = state["evidence"][0]
    assert failed["provenance"] == "synapse_hosted_mcp"
    assert failed["tool"] == "gitea.list_issues"
    assert failed["observed"]["attempted_capability"] == "gitea.list_issues"
    assert failed["observed"]["attempted_provenance"] == "synapse_hosted_mcp"



def test_support_escalation_by_issue_number(db):
    store = demo_store()
    result = asyncio.run(_engine(store).run("Investigate issue 1", "maya.lin"))
    assert result["intent"] == "support_escalation"
    assert result["status"] == "COMPLETED"
    assert result["proposed_actions"][0]["target_record"] == "1"


def test_blast_radius_links_exact_product_to_open_orders(db):
    store = demo_store()
    store["issues"][0]["body"] += "\nAffected component: SKU-ROTOR-01"
    result = asyncio.run(
        _engine(store).run("What is the blast radius of issue 1?", "maya.lin")
    )

    assert result["intent"] == "blast_radius"
    assert result["status"] == "COMPLETED"
    radius = result["blast_radius"]
    assert radius["issue"] == "1"
    assert [p["ref"] for p in radius["products"]] == ["SKU-ROTOR-01"]
    assert radius["exposed_units"] == 30.0
    assert radius["exposed_value"] == 5520.0
    assert [o["ref"] for o in radius["affected_orders"]] == ["SO2612-0001"]
    assert [c["name"] for c in radius["affected_customers"]] == ["Apex Components"]
    assert radius["formula"]
    assert radius["score"] > 0
    finding = next(f for f in result["findings"] if f["finding_type"] == "blast_radius")
    assert finding["fact_category"] == "DERIVED"

    edges = repository.list_relationships(investigation_id=result["investigation_id"])
    edge = next(
        e
        for e in edges
        if e["source_system"] == "gitea" and e["target_system"] == "dolibarr"
    )
    assert edge["source_record_id"] == "1"
    assert edge["target_record_id"] == "1"
    assert edge["target_object_type"] == "product"
    assert edge["verification_status"] == "VERIFIED"
    assert edge["match_method"] == "gitea.issue_text+exact_product_ref"


def test_blast_radius_refuses_to_guess_a_product_from_a_name(db):
    store = demo_store()
    # The issue talks about a "rotor" but never names the exact SKU.
    result = asyncio.run(
        _engine(store).run("What is the business impact of issue 1?", "maya.lin")
    )

    assert result["intent"] == "blast_radius"
    radius = result["blast_radius"]
    assert radius["products"] == []
    assert radius["affected_orders"] == []
    assert any("exact SKU" in note for note in result["limitations"])
    assert any(f["finding_type"] == "relationship_gap" for f in result["findings"])


def test_unavailable_source_is_recorded_not_invented(db):
    store = demo_store()

    class BrokenDolibarr(FakeDolibarr):
        def list_sales_orders(self, *args, **kwargs):
            raise RuntimeError("order service down")

    dol = BrokenDolibarr(store)
    engine = InvestigationEngine(dol, FakeGitea(store))
    result = asyncio.run(engine.run("Why is the customer Apex Components delayed?", "maya.lin"))
    assert any(e["retrieval_status"] == "UNAVAILABLE" for e in result["evidence"])
    assert any("unavailable" in note.lower() for note in result["limitations"])
