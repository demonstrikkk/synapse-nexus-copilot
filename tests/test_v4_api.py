"""API-level tests for the v4 Nexus routes.

These exercise the real FastAPI app, the real control-plane schema and the real
approval/execution code, with only the two external systems replaced by the
in-memory fakes. Nothing here asserts on fabricated business data.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent_orchestrator.config import reset_settings_cache
from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.governance.approval import ApprovalService, ExecutionEngine
from agent_orchestrator.main import app
from agent_orchestrator.orchestration.capabilities import CapabilityRegistry, build_capabilities
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine
from agent_orchestrator.runtime import set_runtime

from .fakes import FakeDolibarr, FakeGitea, demo_store


class FakeRuntime:
    """Runtime container backed by the in-memory fakes."""

    def __init__(self, store):
        self.store = store
        self.dolibarr = FakeDolibarr(store)
        self.gitea = FakeGitea(store)
        self._registry = CapabilityRegistry(build_capabilities(self.dolibarr, self.gitea))
        self._execution = ExecutionEngine(
            self.dolibarr,
            self.gitea,
            dolibarr_write_factory=lambda: FakeDolibarr(store, read_only=False),
            gitea_write_factory=lambda: FakeGitea(store, read_only=False),
        )

    def health(self):
        return {
            "mode": "test",
            "dolibarr": {"status": "CONNECTED", "base_url": "http://dolibarr.test"},
            "gitea": {"status": "CONNECTED", "base_url": "http://gitea.test"},
            "synapse": {"status": "AVAILABLE"},
            "llm": {"status": "NOT_CONFIGURED"},
            "missing_live_requirements": [],
            "missing_write_requirements": [],
            "config": {},
        }

    def dolibarr_read(self):
        return self.dolibarr

    def gitea_read(self):
        return self.gitea

    def registry(self):
        return self._registry

    def investigation_engine(self):
        return InvestigationEngine(self.dolibarr, self.gitea, registry=self._registry)

    def execution_engine(self):
        return self._execution

    def approvals(self):
        return ApprovalService(
            self.dolibarr, self.gitea, self._execution, secret="test-approval-secret", ttl_minutes=15
        )


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    monkeypatch.setenv("DOLIBARR_BASE_URL", "http://dolibarr.test")
    monkeypatch.setenv("DOLIBARR_API_KEY", "read-key")
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.test")
    monkeypatch.setenv("GITEA_TOKEN", "read-token")
    monkeypatch.setenv("GITEA_OWNER", "nexus-admin")
    monkeypatch.setenv("GITEA_REPO", "support")
    reset_settings_cache()
    init_control_db()

    store = demo_store()
    set_runtime(FakeRuntime(store))
    try:
        with TestClient(app) as client:
            yield client, store
    finally:
        set_runtime(None)
        reset_settings_cache()


def _token(client: TestClient, username: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_status_reports_counts_and_builds(api):
    client, _ = api
    token = _token(client, "maya.lin", "ops-manager-2026")
    response = client.get("/api/nexus/status", headers=_auth(token))
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "test"
    assert set(body["counts"]) == {
        "investigations",
        "pending_approvals",
        "executions",
        "verified_executions",
    }
    assert isinstance(body["builds"], list)


def test_public_health_summary_is_secret_free(api):
    client, _ = api
    # The sign-in screen needs a dependency summary before it has a token.
    response = client.get("/api/nexus/health")
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {
        "mode",
        "dolibarr",
        "gitea",
        "synapse",
        "llm",
        "council",
        "missing_live_requirements",
        "missing_write_requirements",
    }
    assert "config" not in body
    assert "counts" not in body
    # The detailed operator status remains authenticated.
    assert client.get("/api/nexus/status").status_code == 401


def test_investigation_creates_evidence_and_events(api):
    client, _ = api
    token = _token(client, "maya.lin", "ops-manager-2026")
    response = client.post(
        "/api/nexus/investigations",
        json={"query": "Why is the customer Apex Components delayed?"},
        headers=_auth(token),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["investigation_id"].startswith("INV-")
    assert body["evidence"], "investigation must record evidence"
    assert body["findings"]

    detail = client.get(
        f"/api/nexus/investigations/{body['investigation_id']}", headers=_auth(token)
    )
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["investigation"]["investigation_id"] == body["investigation_id"]
    assert detail_body["events"]

    replay = client.get(
        f"/api/nexus/investigations/{body['investigation_id']}/events",
        params={"after": 0},
        headers=_auth(token),
    )
    assert replay.status_code == 200
    events = replay.json()["events"]
    assert events == sorted(events, key=lambda event: event["sequence"])
    assert events[0]["sequence"] >= 1


def test_approval_decision_executes_and_verifies(api):
    client, store = api
    token = _token(client, "maya.lin", "ops-manager-2026")
    proposer = _token(client, "junior.analyst", "analyst-2026")
    investigation = client.post(
        "/api/nexus/investigations",
        json={"query": "Why is the customer Apex Components delayed?"},
        headers=_auth(proposer),
    ).json()
    action = investigation["proposed_actions"][0]
    assert action["action_type"] == "gitea.comment_issue"

    proposed = client.post(
        "/api/nexus/approvals",
        json={"investigation_id": investigation["investigation_id"], "action_id": action["action_id"]},
        headers=_auth(proposer),
    )
    assert proposed.status_code == 200, proposed.text
    approval = proposed.json()
    assert approval["status"] == "PENDING_APPROVAL"

    decided = client.post(
        f"/api/nexus/approvals/{approval['approval_id']}/decide",
        json={"approve": True},
        headers=_auth(token),
    )
    assert decided.status_code == 200, decided.text
    result = decided.json()
    assert result["approval"]["status"] == "EXECUTED"
    assert result["execution"]["verification"]["verified"] is True
    assert len(store["comments"][1]) == 1

    executions = client.get("/api/nexus/executions", headers=_auth(token)).json()
    assert executions["executions"][0]["status"] == "SUCCEEDED"
    assert executions["receipts"]


def test_analyst_cannot_approve_via_api(api):
    client, _ = api
    manager = _token(client, "maya.lin", "ops-manager-2026")
    analyst = _token(client, "junior.analyst", "analyst-2026")
    investigation = client.post(
        "/api/nexus/investigations",
        json={"query": "Why is the customer Apex Components delayed?"},
        headers=_auth(manager),
    ).json()
    action = investigation["proposed_actions"][0]
    approval = client.post(
        "/api/nexus/approvals",
        json={"investigation_id": investigation["investigation_id"], "action_id": action["action_id"]},
        headers=_auth(manager),
    ).json()

    denied = client.post(
        f"/api/nexus/approvals/{approval['approval_id']}/decide",
        json={"approve": True},
        headers=_auth(analyst),
    )
    assert denied.status_code == 403


def test_investigation_requires_authentication(api):
    client, _ = api
    response = client.post("/api/nexus/investigations", json={"query": "anything"})
    assert response.status_code == 401


def test_stream_requires_a_single_use_token_not_a_long_lived_jwt(api):
    client, _ = api
    jwt = _token(client, "maya.lin", "ops-manager-2026")

    rejected = client.get(
        "/api/nexus/investigations/stream",
        params={"query": "Why is the customer Apex Components delayed?", "token": jwt},
    )
    assert rejected.status_code == 401

    minted = client.post("/api/auth/stream-token", headers=_auth(jwt))
    assert minted.status_code == 200, minted.text
    stream_token = minted.json()["stream_token"]

    accepted = client.get(
        "/api/nexus/investigations/stream",
        params={
            "query": "Why is the customer Apex Components delayed?",
            "stream_token": stream_token,
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert '"type": "result"' in accepted.text

    reused = client.get(
        "/api/nexus/investigations/stream",
        params={
            "query": "Why is the customer Apex Components delayed?",
            "stream_token": stream_token,
        },
    )
    assert reused.status_code == 401


def test_blast_radius_api_and_relationship_graph(api):
    client, store = api
    store["issues"][0]["body"] += "\nAffected component: SKU-ROTOR-01"
    token = _token(client, "maya.lin", "ops-manager-2026")

    response = client.post(
        "/api/nexus/investigations",
        json={"query": "What is the blast radius of issue #1?"},
        headers=_auth(token),
    )
    assert response.status_code == 200, response.text
    investigation = response.json()
    assert investigation["intent"] == "blast_radius"
    assert investigation["blast_radius"]["exposed_units"] == 30.0
    assert investigation["blast_radius"]["affected_orders"][0]["ref"] == "SO2612-0001"

    graph = client.get(
        "/api/nexus/relationships",
        params={"investigation_id": investigation["investigation_id"]},
        headers=_auth(token),
    )
    assert graph.status_code == 200, graph.text
    body = graph.json()
    assert body["summary"]["verified"] >= 1
    assert any(row["verification_status"] == "VERIFIED" for row in body["relationships"])

    anonymous = client.get(
        "/api/nexus/relationships",
        params={"investigation_id": investigation["investigation_id"]},
    )
    assert anonymous.status_code == 401
