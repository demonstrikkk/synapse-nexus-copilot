from __future__ import annotations

import httpx

from agent_orchestrator.config import SIEConfig
from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.intelligence.intent import classify, deterministic_classify
from agent_orchestrator.intelligence.semantic import SemanticIndex, assist


def _fake_sie(request: httpx.Request) -> httpx.Response:
    """Deterministic 2-D embeddings: axis 0 = logistics, axis 1 = support.

    Enough to prove the plumbing and the gating without a network call.
    """
    import json

    payload = json.loads(request.content)
    items = []
    for item in payload["items"]:
        text = item["text"].lower()
        logistics = sum(
            word in text
            for word in ("ship", "deliver", "late", "order", "stock", "reorder", "part", "consignment", "warehouse")
        )
        support = sum(
            word in text
            for word in ("issue", "ticket", "escalat", "complaint", "support", "unresolved")
        )
        items.append(
            {
                "id": item["id"],
                "dense": {"dims": 2, "dtype": "float32", "values": [logistics + 0.01, support + 0.01]},
            }
        )
    return httpx.Response(200, json={"model": "fake", "items": items, "usage": {}})


def _index() -> SemanticIndex:
    return SemanticIndex(
        SIEConfig(api_key="test-key", base_url="https://sie.test", encode_model="fake"),
        transport=httpx.MockTransport(_fake_sie),
    )


def test_assist_is_skipped_when_the_baseline_is_confident():
    baseline = deterministic_classify("Which products are at risk of a stock shortage?")
    assert baseline.intent == "inventory_procurement"
    assert assist("Which products are at risk of a stock shortage?", baseline.intent, baseline.confidence, _index()) is None


def test_assist_rescues_an_unclassified_paraphrase(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()

    query = "The Apex consignment is stuck in the warehouse queue."
    baseline = deterministic_classify(query)
    assert baseline.intent == "unknown"
    assert baseline.confidence < 0.5

    result = assist(query, baseline.intent, baseline.confidence, _index())
    assert result is not None
    assert result["intent"] == "fulfilment_investigation"
    assert 0.0 < float(result["confidence"]) <= 0.72


def test_classify_keeps_identifiers_from_the_deterministic_path(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()

    result = classify(
        "The CU-APEX-001 consignment is stuck in the warehouse queue.",
        llm=None,
        semantic=_index(),
    )
    assert result.intent == "fulfilment_investigation"
    assert result.entities["customer_code"] == "CU-APEX-001"


def test_assist_returns_nothing_without_a_key(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()

    index = SemanticIndex(SIEConfig(), transport=httpx.MockTransport(_fake_sie))
    assert index.enabled is False
    assert assist("vague question", "unknown", 0.0, index) is None
