"""Executable portion of the ground-truth question set.

Each test maps to one or more rows of ``docs/GROUND_TRUTH_QUESTIONS.md``. The
point is not that the answer sounds right: it is that the identifiers, the
arithmetic and the uncertainty statements are exactly the documented ones.
"""
from __future__ import annotations

import asyncio

import pytest

from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

from .fakes import FakeDolibarr, FakeGitea, demo_store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    return tmp_path


def _engine(store, *, gitea=True):
    return InvestigationEngine(
        FakeDolibarr(store, read_only=True),
        FakeGitea(store, read_only=True) if gitea else None,
    )


def _run(store, query, *, gitea=True):
    return asyncio.run(_engine(store, gitea=gitea).run(query, "maya.lin"))


def _finding(result, finding_type):
    return next(f for f in result["findings"] if f["finding_type"] == finding_type)


# Rows 1, 4, 6 ------------------------------------------------------------
def test_q1_fulfilment_delay_is_explained_by_the_rotor_shortfall(db):
    result = _run(demo_store(), "Why is the customer Apex Components delayed?")

    assert result["intent"] == "fulfilment_investigation"
    assert result["resolution"]["customer_code"] == "CU-APEX-001"
    assert result["summary_facts"]["orders"] == 1
    assert result["summary_facts"]["open_orders"] == 1
    assert result["summary_facts"]["shortfall_lines"] == 1
    assert result["summary_facts"]["open_issues"] == 1

    root_cause = _finding(result, "root_cause")
    # Causation is a hypothesis because lead time is not a connected source.
    assert root_cause["fact_category"] == "HYPOTHESIS"
    assert "lead time" in root_cause["claim"].lower()

    action = result["proposed_actions"][0]
    assert action["action_type"] == "gitea.comment_issue"
    assert action["target_record"] == "1"
    assert action["requires_approval"] is True


# Rows 2, 3, 5 ------------------------------------------------------------
def test_q2_q3_q5_inventory_is_deterministic_and_excludes_healthy_stock(db):
    result = _run(demo_store(), "Which products are at risk of a stock shortage?")

    assert result["intent"] == "inventory_procurement"
    inventory = _finding(result, "inventory")
    assert inventory["risk_breakdown"] == {"low_stock_products": 1, "total_products": 2}
    assert "1 of 2" in inventory["claim"]

    procurement = _finding(result, "procurement")
    # (2 * 50 - 12) * 118 = 88 * 118 = 10384.00
    assert procurement["risk_breakdown"]["exposure"] == 10384.00
    assert procurement["fact_category"] == "DERIVED"

    impact = _finding(result, "impact")
    assert impact["risk_breakdown"]["affected_orders"] == 1

    rec = result["recommendations"][0]
    # Inventory replenishment uses (2 * reorder - stock), not the order gap.
    assert "88 x SKU-ROTOR-01" in rec["summary"]


# Row 4 -------------------------------------------------------------------
def test_q4_supplier_order_quantity_uses_the_order_gap(db):
    store = demo_store()
    # Remove the support issue so fulfilment falls back to the supplier draft.
    store["issues"] = []
    result = _run(store, "Why is the customer Apex Components delayed?")

    action = result["proposed_actions"][0]
    assert action["action_type"] == "dolibarr.create_supplier_order"
    line = action["parameters"]["lines"][0]
    assert line["product_ref"] == "SKU-ROTOR-01"
    assert line["qty"] == 18  # 30 ordered - 12 on hand
    assert line["unit_price"] == 118.0
    assert action["requires_approval"] is True


# Rows 8, 10, 11 ----------------------------------------------------------
def test_q8_q10_customer_360_totals_are_sourced_not_recomputed(db):
    result = _run(demo_store(), "Give me a complete picture of the customer Apex Components")

    assert result["intent"] == "customer_360"
    assert result["summary_facts"] == {
        "orders": 1,
        "order_value": 7200.00,
        "shortfall_lines": 1,
        "issues": 1,
        "open_issues": 1,
    }
    service = _finding(result, "service_risk")
    assert service["risk_breakdown"] == {"issues": 1, "open": 1, "high_priority": 1}
    assert service["severity"] == "HIGH"


# Row 14 ------------------------------------------------------------------
def test_q14_northwind_bearing_stock_is_healthy_not_short(db):
    result = _run(demo_store(), "Investigate support escalation for Northwind Traders")

    assert result["intent"] == "support_escalation"
    assert result["resolution"]["customer_code"] == "CU-NORTH-002"
    assert result["summary_facts"]["shortfall_lines"] == 0
    assert result["summary_facts"]["orders"] == 0


# Rows 13, 16 -------------------------------------------------------------
def test_q13_issue_escalation_resolves_customer_from_the_label(db):
    result = _run(demo_store(), "Investigate issue 1")

    assert result["intent"] == "support_escalation"
    assert result["resolution"]["customer_code"] == "CU-APEX-001"
    assert result["summary_facts"]["orders"] == 1
    assert result["summary_facts"]["shortfall_lines"] == 1


# Rows 18, 20, 21 ---------------------------------------------------------
def test_q18_blast_radius_is_exact_product_then_open_orders(db):
    store = demo_store()
    store["issues"][0]["body"] += "\nAffected component: SKU-ROTOR-01"
    result = _run(store, "What is the blast radius of issue 1?")

    radius = result["blast_radius"]
    assert [p["ref"] for p in radius["products"]] == ["SKU-ROTOR-01"]
    assert radius["exposed_units"] == 30.0
    assert radius["exposed_value"] == 5520.00
    assert [o["ref"] for o in radius["affected_orders"]] == ["SO2612-0001"]
    assert [c["name"] for c in radius["affected_customers"]] == ["Apex Components"]

    # min(1, 0.40 + 0.30*0.2 + 0.20*0.552 + 0.10) = 0.6704 -> 0.670
    assert radius["score"] == 0.670
    assert radius["risk_breakdown"] == {
        "open_blocker": 1,
        "affected_orders": 1,
        "exposed_value": 5520.00,
        "high_priority": 1,
    }
    assert _finding(result, "blast_radius")["fact_category"] == "DERIVED"


# Row 19 ------------------------------------------------------------------
def test_q19_blast_radius_without_an_exact_sku_refuses_to_guess(db):
    result = _run(demo_store(), "What is the business impact of issue 1?")

    radius = result["blast_radius"]
    assert radius["products"] == []
    assert radius["affected_orders"] == []
    assert radius["score"] == 0.0
    assert any(f["finding_type"] == "relationship_gap" for f in result["findings"])
    assert any("exact SKU" in note for note in result["limitations"])


# Row 22 ------------------------------------------------------------------
def test_q22_blast_radius_score_for_a_normal_priority_issue(db):
    result = _run(demo_store(), "What is the blast radius of issue 2?")

    radius = result["blast_radius"]
    assert [p["ref"] for p in radius["products"]] == ["SKU-BEARING-02"]
    # 40 * 42 = 1680.00 for the bearing line on the Apex order.
    assert radius["exposed_value"] == 1680.00
    # min(1, 0.40 + 0.30*0.2 + 0.20*0.168 + 0) = 0.4936 -> 0.494
    assert radius["score"] == 0.494
    assert radius["risk_breakdown"]["high_priority"] == 0


# Rows 24, 25 -------------------------------------------------------------
def test_q24_two_matching_customers_force_clarification(db):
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
    result = _run(store, "Why is the customer Apex delayed?")

    assert result["status"] == "NEEDS_CLARIFICATION"
    assert len(result["clarification"]["candidates"]) >= 2
    assert result["proposed_actions"] == []


def test_q25_unknown_customer_is_not_fabricated(db):
    result = _run(demo_store(), "Why is the customer Globex delayed?")

    assert result["status"] == "NEEDS_CLARIFICATION"
    assert result["proposed_actions"] == []
    assert not any(
        "globex" in str(e.get("observed", "")).lower() for e in result["evidence"]
    )


# Row 26 ------------------------------------------------------------------
def test_q26_unknown_issue_is_not_swapped_for_a_neighbour(db):
    result = _run(demo_store(), "What is the blast radius of issue 999?")

    radius = result.get("blast_radius") or {}
    assert radius.get("products", []) == []
    assert radius.get("affected_orders", []) == []


# Row 27 ------------------------------------------------------------------
def test_q27_unavailable_source_is_recorded_as_unavailable(db):
    store = demo_store()

    class BrokenDolibarr(FakeDolibarr):
        def list_products(self, *args, **kwargs):
            raise RuntimeError("dolibarr down")

        def get_product(self, *args, **kwargs):
            raise RuntimeError("dolibarr down")

    engine = InvestigationEngine(BrokenDolibarr(store, read_only=True), FakeGitea(store, read_only=True))
    result = asyncio.run(engine.run("Which products are at risk of a stock shortage?", "maya.lin"))

    unavailable = [
        e for e in result["evidence"] if str(e.get("retrieval_status", "")).upper() in {"UNAVAILABLE", "UNKNOWN"}
    ]
    assert unavailable, "the failed read must be recorded, not silently dropped"
    assert not result["proposed_actions"]


# Row 29 ------------------------------------------------------------------
def test_q29_unknown_freshness_never_inflates_confidence(db):
    store = demo_store()
    store["issues"][0]["updated_at"] = None
    result = _run(store, "Why is the customer Apex Components delayed?")

    unknown = [e for e in result["evidence"] if str(e.get("freshness", "")).upper() == "UNKNOWN"]
    assert unknown, "a source without a timestamp must be reported as UNKNOWN"
    assert result["confidence_meaning"].lower().find("unknown") >= 0
    assert result["answer_reliability"]["status"] == "UNCALIBRATED"
