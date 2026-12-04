from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

import pytest

from agent_orchestrator.council import memory
from agent_orchestrator.council.consensus import compute_consensus, merge_findings
from agent_orchestrator.council.graph import CouncilGraph
from agent_orchestrator.council.specialists import sanitize_opinion
from agent_orchestrator.council.toolforge import (
    FORGE_CATALOG,
    ForgeRequest,
    ForgeService,
    _module_name,
    match_request,
)
from agent_orchestrator.council.types import (
    Claim,
    Critique,
    Polarity,
    SpecialistOpinion,
    Stance,
    ToolRequest,
)
from agent_orchestrator.council.variants import VARIANTS, list_variants


# ── fakes ───────────────────────────────────────────────────────────────────
class FakeEngine:
    """Stands in for the proven investigation engine; returns real result shape."""

    def __init__(self, evidence: Optional[List[Dict[str, Any]]] = None) -> None:
        self.evidence = evidence if evidence is not None else _evidence()

    async def run(self, query: str, actor: str, emit: Any = None) -> Dict[str, Any]:
        return {
            "investigation_id": "INV-TEST0001",
            "query": query,
            "intent": "fulfilment_investigation",
            "intent_detail": {"objective": "Explain the delay.", "confidence": 0.8},
            "status": "COMPLETED",
            "headline": "Apex Components is delayed by a stock-out.",
            "answer": "Baseline answer.",
            "evidence": self.evidence,
            "findings": [{"key": "stock", "claim": "Stock is below the reorder point."}],
            "recommendations": [],
            "proposed_actions": [],
            "limitations": [],
            "tool_calls": 3,
            "confidence": 0.8,
        }


class FakeRegistry:
    def __init__(self) -> None:
        self._ids = ["dolibarr.list_products", "gitea.list_issues"]

    def ids(self) -> List[str]:
        return list(self._ids)

    def get(self, capability_id: str) -> None:
        return None

    def register(self, capability: Any) -> None:
        self._ids.append(capability.id)

    async def invoke(self, capability_id: str, arguments: Any = None) -> Any:
        raise AssertionError("deterministic council must not invoke tools")


def _evidence() -> List[Dict[str, Any]]:
    return [
        {
            "evidence_id": "EV-1",
            "source_system": "dolibarr",
            "tool": "dolibarr.get_product",
            "record_type": "product",
            "record_id": "2",
            "freshness": "CURRENT",
            "retrieval_status": "CURRENT",
            "observed": {"ref": "SKU-ROTOR-01", "stock": 3, "seuil": 10},
        },
        {
            "evidence_id": "EV-2",
            "source_system": "gitea",
            "tool": "gitea.get_issue",
            "record_type": "issue",
            "record_id": "1",
            "freshness": "CURRENT",
            "retrieval_status": "CURRENT",
            "observed": {"title": "Rotor order still unresolved", "state": "open"},
        },
    ]


@pytest.fixture(autouse=True)
def _isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    from agent_orchestrator.control_db import init_control_db

    init_control_db()
    memory._ensured.clear()


# ── variants ────────────────────────────────────────────────────────────────
def test_five_variants_are_distinct_topologies():
    variants = list_variants()
    assert [item["id"] for item in variants] == [
        "v1_direct",
        "v2_plan_execute",
        "v3_supervisor",
        "v4_reflexion",
        "v5_council",
    ]
    assert VARIANTS["v5_council"].debate_rounds == 2
    assert VARIANTS["v5_council"].use_memory and VARIANTS["v5_council"].use_rag
    assert VARIANTS["v1_direct"].expected_llm_calls == (1, 1)


# ── consensus ───────────────────────────────────────────────────────────────
def _opinion(role: str, stance: Stance, polarity: Polarity, key: str = "stock") -> SpecialistOpinion:
    return SpecialistOpinion(
        specialist=role,
        stance=stance,
        claims=[Claim(key=key, text="claim", category="DERIVED", evidence_ids=["EV-1"], polarity=polarity)],
        confidence=0.6,
    )


def test_any_block_vetoes_proceed():
    opinions = [
        _opinion("fulfilment", Stance.PROCEED, Polarity.SUPPORT),
        _opinion("support", Stance.PROCEED, Polarity.SUPPORT),
        _opinion("risk", Stance.BLOCK, Polarity.REFUTE),
    ]
    consensus = compute_consensus(opinions, [], evidence_count=2)
    assert consensus.decision == "BLOCK"
    assert consensus.confidence <= 0.95
    assert any("fulfilment" in item for item in consensus.dissent)


def test_opposing_claims_on_same_key_become_a_conflict():
    opinions = [
        _opinion("fulfilment", Stance.CAUTION, Polarity.SUPPORT),
        _opinion("finance", Stance.CAUTION, Polarity.REFUTE),
    ]
    consensus = compute_consensus(opinions, [], evidence_count=2)
    assert [conflict.key for conflict in consensus.conflicts] == ["stock"]
    assert consensus.decision in {"CAUTION", "BLOCK"}
    findings = merge_findings(opinions, consensus)
    assert findings[0]["polarity"] == "CONTESTED"
    assert findings[0]["fact_category"] == "HYPOTHESIS"


def test_single_opinion_has_no_agreement_and_no_proceed():
    """A lone specialist must not look like unanimous consensus."""
    consensus = compute_consensus(
        [_opinion("fulfilment", Stance.PROCEED, Polarity.SUPPORT)],
        [],
        evidence_count=3,
    )
    assert consensus.agreement == 0.0
    assert consensus.decision == "CAUTION"
    assert any("no quorum" in item for item in consensus.dissent)


def test_no_evidence_is_insufficient_not_confident():
    consensus = compute_consensus([], [], evidence_count=0)
    assert consensus.decision == "INSUFFICIENT"
    assert consensus.confidence == 0.0


def test_sanitize_drops_invented_evidence_and_downgrades_claim():
    opinion = SpecialistOpinion(
        specialist="finance",
        stance=Stance.PROCEED,
        claims=[
            Claim(key="cost", text="spend is 1000", category="SOURCE_FACT", evidence_ids=["EV-999"]),
        ],
    )
    cleaned = sanitize_opinion(opinion, ["EV-1"])
    assert cleaned.claims[0].evidence_ids == []
    assert cleaned.claims[0].category == "HYPOTHESIS"
    assert any("unsupported claim downgraded" in item for item in cleaned.missing_evidence)


# ── graph ───────────────────────────────────────────────────────────────────
def _run(variant: str, query: str = "Why is Apex Components delayed?") -> Dict[str, Any]:
    graph = CouncilGraph(engine=FakeEngine(), registry=FakeRegistry(), llm=None, semantic=None)
    return asyncio.run(graph.run(query, "maya.lin", variant=variant, run_id="RUN-TEST0001"))


def test_v3_graph_completes_and_persists_real_evidence():
    result = _run("v3_supervisor")
    assert result["run_id"] == "RUN-TEST0001"
    assert result["status"] in {"COMPLETED", "BLOCKED", "NEEDS_CLARIFICATION"}
    assert [row["evidence_id"] for row in result["evidence"]] == ["EV-1", "EV-2"]
    assert result["consensus"]["decision"] in {"PROCEED", "CAUTION", "BLOCK", "INSUFFICIENT"}
    assert result["usage"].get("calls", 0) == 0  # no model configured → deterministic
    assert result["narrative_source"] == "deterministic"
    assert result["opinions"], "v3 must still produce specialist opinions"


def test_v5_graph_debates_and_records_agent_messages():
    result = _run("v5_council", "Which products are at risk of a stock shortage?")
    assert result["consensus"]["rounds"] >= 1
    assert result["critiques"], "a debate must produce critiques"
    messages = memory.list_messages("RUN-TEST0001")
    assert messages, "the A2A transcript must be persisted"
    assert {message["sender"] for message in messages} >= {"orchestrator", "evidence_engine", "consensus"}
    assert all(message["run_id"] == "RUN-TEST0001" for message in messages)


def test_v1_skips_debate():
    result = _run("v1_direct")
    assert result["critiques"] == []
    assert result["consensus"]["rounds"] == 0


def test_v4_runs_exactly_one_debate_round():
    result = _run("v4_reflexion")
    assert result["consensus"]["rounds"] == 1
    assert result["critiques"]


def test_unknown_variant_falls_back_to_default():
    result = _run("does_not_exist")
    assert result["variant"] == "v3_supervisor"


# ── tool forge ──────────────────────────────────────────────────────────────
def test_forge_catalogue_maps_aliases():
    entry = match_request(ToolRequest(capability="purchase_prices", reason="need cost"))
    assert entry is not None and entry.name == "dolibarr_supplier_prices"
    assert match_request(ToolRequest(capability="totally_unknown_thing", reason="x")) is None


def test_forged_module_name_is_not_double_prefixed():
    """Regression: the module was written as dolibarr_dolibarr_*.py."""
    assert _module_name(FORGE_CATALOG["dolibarr.supplier_prices"]) == "dolibarr_supplier_prices"
    assert _module_name(FORGE_CATALOG["gitea.repository_metadata"]) == "gitea_repository_metadata"


def test_forge_refuses_an_unknown_client_method():
    entry = ForgeRequest(
        name="dolibarr_fake_tool",
        system="dolibarr",
        title="Fake",
        description="Not real.",
        client_method="does_not_exist",
        path="/fake",
        result_key="fake",
    )
    outcome = ForgeService().forge(entry, write_file=False)
    assert outcome.status == "REJECTED"
    assert "no method" in outcome.validation["detail"]


def test_forge_refuses_to_duplicate_an_exposed_route():
    entry = ForgeRequest(
        name="dolibarr_products_again",
        system="dolibarr",
        title="Products again",
        description="Duplicate of the adapter route.",
        client_method="list_products",
        path="/products",
        result_key="products",
    )
    outcome = ForgeService().forge(entry, write_file=False)
    assert outcome.status == "REJECTED"
    assert "already exposed" in outcome.validation["detail"]


def test_forged_tool_requires_validated_status_before_approval():
    service = ForgeService()
    memory.upsert_forged_tool(
        {
            "name": "dolibarr_supplier_prices",
            "system": "dolibarr",
            "title": "Supplier prices",
            "description": "x",
            "source_route": "/supplier-prices/{product_id}",
            "method": "GET",
            "input_schema": {},
        },
        status="REJECTED",
    )
    with pytest.raises(ValueError):
        service.approve("dolibarr_supplier_prices", "maya.lin")


# ── API gate ────────────────────────────────────────────────────────────────
def test_council_api_is_opt_in(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from agent_orchestrator.config import reset_settings_cache
    from agent_orchestrator.main import app

    monkeypatch.setenv("NEXUS_DEMO_SEED", "true")
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    monkeypatch.delenv("NEXUS_COUNCIL_ENABLED", raising=False)
    reset_settings_cache()
    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "maya.lin", "password": "ops-manager-2026"},
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        response = client.get("/api/council/status", headers=headers)
    assert response.status_code == 200
    assert response.json()["enabled"] is False

    reset_settings_cache()
