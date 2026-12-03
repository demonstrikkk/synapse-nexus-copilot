import asyncio

import pytest

from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.evidence.model import load_evidence
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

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


def test_customer_360_links_dolibarr_and_gitea(db):
    store = demo_store()
    result = asyncio.run(
        _engine(store).run("Give me a complete picture of the customer Apex Components", "maya.lin")
    )
    assert result["intent"] == "customer_360"
    assert result["status"] == "COMPLETED"
    assert result["resolution"]["dolibarr_customer_id"] == "2"
    assert any(f["finding_type"] == "service_risk" for f in result["findings"])


def test_support_escalation_by_issue_number(db):
    store = demo_store()
    result = asyncio.run(_engine(store).run("Investigate issue 1", "maya.lin"))
    assert result["intent"] == "support_escalation"
    assert result["status"] == "COMPLETED"
    assert result["proposed_actions"][0]["target_record"] == "1"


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
