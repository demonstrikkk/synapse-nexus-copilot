from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agent_orchestrator.config import reset_settings_cache
from agent_orchestrator.control_db import init_control_db
from agent_orchestrator.main import app
from agent_orchestrator.persistence import repository
from agent_orchestrator.runtime import set_runtime

from .fakes import FakeDolibarr, FakeGitea, demo_store
from .test_v4_api import FakeRuntime

SECRET = "change-webhook-secret-for-tests"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    monkeypatch.setenv("NEXUS_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("DOLIBARR_BASE_URL", "http://dolibarr.test")
    monkeypatch.setenv("DOLIBARR_API_KEY", "read-key")
    monkeypatch.setenv("GITEA_BASE_URL", "http://gitea.test")
    monkeypatch.setenv("GITEA_TOKEN", "read-token")
    monkeypatch.setenv("GITEA_OWNER", "nexus-admin")
    monkeypatch.setenv("GITEA_REPO", "support")
    reset_settings_cache()
    init_control_db()
    set_runtime(FakeRuntime(demo_store()))
    try:
        with TestClient(app) as client:
            yield client
    finally:
        set_runtime(None)
        reset_settings_cache()


def _token(client: TestClient) -> str:
    response = client.post(
        "/api/auth/login", json={"username": "maya.lin", "password": "ops-manager-2026"}
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _event(**overrides):
    body = {
        "source_system": "gitea",
        "source_object_type": "issue",
        "source_record_id": "1",
        "change_type": "updated",
        "occurred_at": "2026-12-04T10:00:00Z",
        "delivery_id": "delivery-1",
        "payload": {"state": "open"},
    }
    body.update(overrides)
    return body


def test_ingest_rejects_missing_or_wrong_secret(api):
    client = api
    assert client.post("/api/nexus/changes/ingest", json=_event()).status_code == 401
    bad = client.post(
        "/api/nexus/changes/ingest",
        json=_event(),
        headers={"X-Nexus-Webhook-Secret": "wrong"},
    )
    assert bad.status_code == 401


def test_ingest_is_idempotent_by_delivery_id(api):
    client = api
    headers = {"X-Nexus-Webhook-Secret": SECRET}

    first = client.post("/api/nexus/changes/ingest", json=_event(), headers=headers)
    assert first.status_code == 202, first.text
    assert first.json()["duplicate"] is False

    second = client.post("/api/nexus/changes/ingest", json=_event(), headers=headers)
    assert second.status_code == 200, second.text
    assert second.json()["duplicate"] is True
    assert second.json()["event"]["event_id"] == first.json()["event"]["event_id"]

    token = _token(client)
    listing = client.get(
        "/api/nexus/changes", headers={"Authorization": f"Bearer {token}"}
    )
    assert listing.status_code == 200
    assert len(listing.json()["events"]) == 1


def test_older_event_is_recorded_out_of_order(api):
    client = api
    headers = {"X-Nexus-Webhook-Secret": SECRET}

    client.post("/api/nexus/changes/ingest", json=_event(), headers=headers)
    older = client.post(
        "/api/nexus/changes/ingest",
        json=_event(
            delivery_id="delivery-0",
            occurred_at="2026-12-04T09:00:00Z",
            payload={"state": "closed"},
        ),
        headers=headers,
    )
    assert older.status_code == 202, older.text
    event = older.json()["event"]
    assert event["sequence"] == 2
    assert event["status"] == "OUT_OF_ORDER"


def test_refresh_recalculates_relationship_impact(api):
    client = api
    repository.upsert_relationship(
        source_system="gitea",
        source_object_type="issue",
        source_record_id="1",
        target_system="dolibarr",
        target_object_type="product",
        target_record_id="8",
        relationship_type="affects",
        match_method="gitea.issue_text+exact_product_ref",
        verification_status="VERIFIED",
        investigation_id="INV-IMPACT1",
    )

    created = client.post(
        "/api/nexus/changes/ingest",
        json=_event(),
        headers={"X-Nexus-Webhook-Secret": SECRET},
    )
    event_id = created.json()["event"]["event_id"]
    token = _token(client)

    refreshed = client.post(
        f"/api/nexus/changes/{event_id}/refresh",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert refreshed.status_code == 200, refreshed.text
    body = refreshed.json()
    assert body["event"]["status"] == "REFRESHED"
    assert body["impact"]["verified_edges"] == 1
    assert body["impact"]["affected_investigations"] == ["INV-IMPACT1"]
    assert {"system": "dolibarr", "object_type": "product", "record_id": "8"} in body[
        "impact"
    ]["affected_nodes"]


def test_refresh_requires_a_management_role(api):
    client = api
    created = client.post(
        "/api/nexus/changes/ingest",
        json=_event(),
        headers={"X-Nexus-Webhook-Secret": SECRET},
    )
    event_id = created.json()["event"]["event_id"]
    login = client.post(
        "/api/auth/login", json={"username": "junior.analyst", "password": "analyst-2026"}
    )
    token = login.json()["access_token"]

    response = client.post(
        f"/api/nexus/changes/{event_id}/refresh",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_audit_chain_verifies_and_detects_tampering(api):
    client = api
    created = client.post(
        "/api/nexus/changes/ingest",
        json=_event(),
        headers={"X-Nexus-Webhook-Secret": SECRET},
    )
    event_id = created.json()["event"]["event_id"]
    token = _token(client)
    client.post(
        f"/api/nexus/changes/{event_id}/refresh",
        headers={"Authorization": f"Bearer {token}"},
    )

    verified = client.get(
        "/api/nexus/audit/verify", headers={"Authorization": f"Bearer {token}"}
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["intact"] is True
    assert verified.json()["checked"] >= 1

    from agent_orchestrator.control_db import get_conn

    conn = get_conn()
    conn.execute("UPDATE audit_events SET outcome = 'TAMPERED' WHERE rowid = 1")
    conn.commit()
    conn.close()

    tampered = client.get(
        "/api/nexus/audit/verify", headers={"Authorization": f"Bearer {token}"}
    )
    assert tampered.status_code == 200
    assert tampered.json()["intact"] is False
    assert tampered.json()["broken_at"]


def test_rate_limit_rejects_a_burst(api, monkeypatch):
    client = api
    token = _token(client)

    from agent_orchestrator import main as app_main
    from agent_orchestrator.config import reset_settings_cache

    monkeypatch.setenv("NEXUS_RATE_LIMIT_PER_MINUTE", "2")
    reset_settings_cache()
    app_main._RATE_BUCKETS.clear()

    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/nexus/status", headers=headers).status_code == 200
    assert client.get("/api/nexus/status", headers=headers).status_code == 200
    limited = client.get("/api/nexus/status", headers=headers)
    assert limited.status_code == 429
    assert int(limited.headers["retry-after"]) >= 1
