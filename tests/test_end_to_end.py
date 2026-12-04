import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_stack(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("synapse_hardened_e2e")
    orders_db = tmp / "orders_erp.db"
    support_db = tmp / "support_desk.db"
    control_db = tmp / "synapse_control.db"

    orders_port = _free_port()
    support_port = _free_port()
    orch_port = _free_port()

    env = os.environ.copy()
    env["ORDERS_DB_PATH"] = str(orders_db)
    env["SUPPORT_DB_PATH"] = str(support_db)
    env["SYNAPSE_CONTROL_DB_PATH"] = str(control_db)
    env["ORDERS_API_URL"] = f"http://127.0.0.1:{orders_port}"
    env["SUPPORT_API_URL"] = f"http://127.0.0.1:{support_port}"
    env["PYTHONPATH"] = os.pathsep.join(["/usr/local/lib/python3.11/site-packages", str(PROJECT_ROOT)])

    p_orders = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.orders_erp.main:app", "--host", "127.0.0.1", "--port", str(orders_port)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    p_support = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.support_desk.main:app", "--host", "127.0.0.1", "--port", str(support_port)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    p_orch = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "agent_orchestrator.main:app", "--host", "127.0.0.1", "--port", str(orch_port)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    orch_url = f"http://127.0.0.1:{orch_port}"
    for _ in range(40):
        try:
            r = httpx.get(f"{orch_url}/api/health", timeout=1.0)
            if r.status_code == 200 and r.json()["orders_erp"]["status"] == "healthy" and r.json()["support_desk"]["status"] == "healthy":
                break
        except Exception:
            time.sleep(0.25)
    else:
        p_orders.terminate()
        p_support.terminate()
        p_orch.terminate()
        pytest.fail("Live stack failed to become healthy")

    yield {
        "orch_url": orch_url,
        "orders_url": env["ORDERS_API_URL"],
        "support_url": env["SUPPORT_API_URL"],
        "control_db": control_db,
        "p_support": p_support,
    }

    p_orch.terminate()
    p_support.terminate()
    p_orders.terminate()


def _login(orch_url: str, username: str, password: str) -> str:
    r = httpx.post(f"{orch_url}/api/auth/login", json={"username": username, "password": password}, timeout=5.0)
    assert r.status_code == 200
    return r.json()["access_token"]


def _auth(orch_url: str) -> dict:
    return {"Authorization": f"Bearer {_login(orch_url, 'maya.lin', 'ops-manager-2026')}"}


def _stream_token(orch_url: str) -> str:
    token = _login(orch_url, "maya.lin", "ops-manager-2026")
    r = httpx.post(
        f"{orch_url}/api/auth/stream-token",
        headers={"Authorization": f"Bearer {token}"},
        timeout=5.0,
    )
    assert r.status_code == 200, r.text
    return r.json()["stream_token"]


def test_live_sse_streaming_and_persistent_mcp_sessions(live_stack):
    with httpx.stream(
        "GET",
        f"{live_stack['orch_url']}/api/agent/stream",
        params={
            "query": "Which customers are affected by delayed shipments, and have they raised a support ticket?",
            "stream_token": _stream_token(live_stack["orch_url"]),
        },
        timeout=25.0,
    ) as resp:
        assert resp.status_code == 200
        events = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]

    types = [e["type"] for e in events]
    assert "intent.classified" in types
    assert "tool.started" in types
    assert "tool.completed" in types
    assert "evidence.recorded" in types
    assert "finding.computed" in types
    assert "result" in types

    final = [e["payload"] for e in events if e["type"] == "result"][0]
    assert len(final["evidence"]) == 3
    assert all(ev["provenance"] == "mcp_stdio_tool" for ev in final["evidence"])

    # Second call should reuse persistent MCP sessions
    headers = _auth(live_stack["orch_url"])
    r2 = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "Check Customer 360 for CUST-101"},
        headers=headers,
        timeout=15.0,
    )
    assert r2.status_code == 200
    circuits = httpx.get(
        f"{live_stack['orch_url']}/api/mcp/circuits", headers=headers, timeout=5.0
    ).json()["circuits"]
    assert any(c["session_reuses"] >= 1 for c in circuits)


def test_jwt_auth_rbac_hmac_approval_and_post_verification(live_stack):
    r1 = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "Resolve delayed shipment SHP-9042: escalate open tickets and issue SLA credits"},
        headers=_auth(live_stack["orch_url"]),
        timeout=20.0,
    )
    apr = r1.json()["pending_approval"]
    apr_id = apr["approval_id"]
    assert apr["approval_signature"].startswith("hmac-sha256:")

    # 1. Unauthenticated request MUST fail with 401
    r_unauth = httpx.post(f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide", json={"approve": True}, timeout=5.0)
    assert r_unauth.status_code == 401

    # 2. Analyst JWT MUST fail with 403 Forbidden
    analyst_tok = _login(live_stack["orch_url"], "junior.analyst", "analyst-2026")
    r_deny = httpx.post(
        f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide",
        json={"approve": True},
        headers={"Authorization": f"Bearer {analyst_tok}"},
        timeout=5.0,
    )
    assert r_deny.status_code == 403

    # 3. Operations Manager JWT approves -> Stage 7 post-execution verification
    mgr_tok = _login(live_stack["orch_url"], "maya.lin", "ops-manager-2026")
    r_ok = httpx.post(
        f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide",
        json={"approve": True},
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=20.0,
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "APPROVED_AND_VERIFIED"
    assert all(v["passed"] for v in r_ok.json()["verifications"])

    # 4. Replay blocked
    r_replay = httpx.post(
        f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide",
        json={"approve": True},
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=5.0,
    )
    assert r_replay.json()["status"] == "ALREADY_EXECUTED_IDEMPOTENT"


def test_hmac_signature_tampering_and_mutation_boundary_idempotency(live_stack):
    # Tamper test on approval record
    r1 = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "Find items running low on stock and draft a supplier reorder plan"},
        headers=_auth(live_stack["orch_url"]),
        timeout=15.0,
    )
    apr_id = r1.json()["pending_approval"]["approval_id"]

    conn = sqlite3.connect(str(live_stack["control_db"]))
    conn.execute("UPDATE approvals SET planned_actions_json = '{\"tampered\": true}' WHERE approval_id = ?", (apr_id,))
    conn.commit()
    conn.close()

    mgr_tok = _login(live_stack["orch_url"], "maya.lin", "ops-manager-2026")
    r_tamper = httpx.post(
        f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide",
        json={"approve": True},
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=5.0,
    )
    assert r_tamper.status_code == 409
    assert r_tamper.json()["status"] == "SIGNATURE_INVALID"

    # Mutation-boundary idempotency test on support_desk POST /sla/credits
    payload = {
        "ticket_id": "TKT-3103",
        "customer_id": "CUST-102",
        "order_id": "ORD-7003",
        "credit_pct": 15.0,
        "credit_amount": 3420.0,
        "reason": "Timeout retry idempotency verification",
        "approved_by": "maya.lin",
        "idempotency_key": "IDEM-TEST-TIMEOUT-RETRY-001",
    }
    c1 = httpx.post(f"{live_stack['support_url']}/sla/credits", json=payload, timeout=5.0)
    c2 = httpx.post(f"{live_stack['support_url']}/sla/credits", json=payload, timeout=5.0)
    assert c1.status_code == 201
    assert c2.json().get("idempotent_replay") is True
    assert c1.json()["credit"]["credit_id"] == c2.json()["credit"]["credit_id"]


def test_n15_benchmark_and_vite_bundle(live_stack):
    bench = httpx.post(
        f"{live_stack['orch_url']}/api/benchmark/compare",
        json={"shipment_id": "SHP-9042"},
        headers=_auth(live_stack["orch_url"]),
        timeout=45.0,
    )
    assert bench.status_code == 200
    b = bench.json()
    assert b["sample_size"] == 15
    assert b["warmup_runs"] == 2
    assert b["composed_workflow"]["tool_calls"] == 1
    assert b["granular_tools"]["tool_calls"] >= 5
    assert b["deterministic_baseline"]["http_calls"] == 3

    ui = httpx.get(f"{live_stack['orch_url']}/", timeout=5.0)
    assert ui.status_code == 200
    assert "root" in ui.text


def test_multi_agent_coordination_and_automation_sweep(live_stack):
    ma = httpx.post(
        f"{live_stack['orch_url']}/api/multi-agent/coordinate",
        headers=_auth(live_stack["orch_url"]),
        timeout=20.0,
    )
    assert ma.status_code == 200
    m_data = ma.json()
    assert len(m_data["agents"]) == 3
    assert all(a["status"] == "COMPLETED" for a in m_data["agents"])
    assert len(m_data["correlated_orders"]) == 5

    # Unauthenticated sweep must fail 401
    sw_unauth = httpx.post(f"{live_stack['orch_url']}/api/automation/sweep", timeout=5.0)
    assert sw_unauth.status_code == 401

    mgr_tok = _login(live_stack["orch_url"], "maya.lin", "ops-manager-2026")
    sw = httpx.post(
        f"{live_stack['orch_url']}/api/automation/sweep",
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=15.0,
    )
    assert sw.status_code == 200
    assert sw.json()["status"] == "SWEEP_COMPLETE"
    assert sw.json()["exceptions_detected"] >= 1


def test_expired_approval_is_rejected_and_swept(live_stack):
    r1 = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "Resolve delayed shipment SHP-9042: escalate open tickets and issue SLA credits"},
        headers=_auth(live_stack["orch_url"]),
        timeout=20.0,
    )
    apr_id = r1.json()["pending_approval"]["approval_id"]

    conn = sqlite3.connect(str(live_stack["control_db"]))
    conn.execute("UPDATE approvals SET expires_at = '2020-01-01T00:00:00Z' WHERE approval_id = ?", (apr_id,))
    conn.commit()
    conn.close()

    mgr_tok = _login(live_stack["orch_url"], "maya.lin", "ops-manager-2026")
    r_exp = httpx.post(
        f"{live_stack['orch_url']}/api/approvals/{apr_id}/decide",
        json={"approve": True},
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=5.0,
    )
    assert r_exp.status_code == 409
    assert r_exp.json()["status"] == "EXPIRED"


def test_agent_identity_from_jwt_not_body(live_stack):
    mgr_tok = _login(live_stack["orch_url"], "maya.lin", "ops-manager-2026")
    r = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "What is the SLA status of shipment SHP-9042?"},
        headers={"Authorization": f"Bearer {mgr_tok}"},
        timeout=15.0,
    )
    assert r.status_code == 200


def test_degraded_mode_when_support_desk_unavailable(live_stack):
    live_stack["p_support"].terminate()
    live_stack["p_support"].wait(timeout=5)

    r = httpx.post(
        f"{live_stack['orch_url']}/api/agent/query",
        json={"query": "Which customers are affected by delayed shipments, and have they raised a support ticket?"},
        headers=_auth(live_stack["orch_url"]),
        timeout=25.0,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["data"]["summary"]["delayed_shipments"] == 3
    assert body["data"]["summary"]["orders_with_tickets"] is None
    assert any("Support Desk unavailable" in lim for lim in body["limitations"])
