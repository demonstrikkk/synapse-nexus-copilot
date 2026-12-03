import asyncio
import json

import pytest

from agent_orchestrator.control_db import get_conn, init_control_db
from agent_orchestrator.governance.approval import ApprovalError, ApprovalService, ExecutionEngine
from agent_orchestrator.orchestration.investigation_engine import InvestigationEngine

from .fakes import FakeDolibarr, FakeGitea, demo_store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSE_CONTROL_DB_PATH", str(tmp_path / "control.db"))
    init_control_db()
    return tmp_path


def _services(store):
    dol_read = FakeDolibarr(store, read_only=True)
    gitea_read = FakeGitea(store, read_only=True)
    execution = ExecutionEngine(
        dol_read,
        gitea_read,
        dolibarr_write_factory=lambda: FakeDolibarr(store, read_only=False),
        gitea_write_factory=lambda: FakeGitea(store, read_only=False),
    )
    service = ApprovalService(dol_read, gitea_read, execution, secret="test-approval-secret", ttl_minutes=15)
    return service, execution


def _investigate(store, query="Why is the customer Apex Components delayed?"):
    engine = InvestigationEngine(FakeDolibarr(store), FakeGitea(store))
    return asyncio.run(engine.run(query, "maya.lin"))


def test_approved_issue_comment_executes_and_verifies(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    assert action["action_type"] == "gitea.comment_issue"

    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    assert approval["status"] == "PENDING_APPROVAL"
    assert approval["approval_signature"]
    assert approval["expires_at"]

    result = service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert result["approval"]["status"] == "EXECUTED"
    execution = result["execution"]
    assert execution["status"] == "SUCCEEDED"
    assert execution["verification"]["verified"] is True
    checks = {c["check"]: c["passed"] for c in execution["verification"]["checks"]}
    assert checks["comment_count_increased"] is True
    assert checks["comment_body_matches"] is True
    assert len(store["comments"][1]) == 1


def test_duplicate_decision_is_idempotent(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    comments_after_first = len(store["comments"][1])

    second = service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert second["duplicate"] is True
    assert second["execution"]["status"] == "SUCCEEDED"
    assert len(store["comments"][1]) == comments_after_first


def test_tampered_action_payload_is_rejected(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )

    tampered = json.loads(json.dumps(approval["planned_actions"]))
    tampered[0]["parameters"]["body"] = "tampered body"
    conn = get_conn()
    conn.execute(
        "UPDATE approvals SET planned_actions_json = ? WHERE approval_id = ?",
        (json.dumps(tampered), approval["approval_id"]),
    )
    conn.commit()
    conn.close()

    with pytest.raises(ApprovalError) as excinfo:
        service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert excinfo.value.http_status == 409
    assert service.get(approval["approval_id"])["status"] == "TAMPERED"


def test_expired_approval_is_rejected(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    conn = get_conn()
    conn.execute(
        "UPDATE approvals SET expires_at = '2000-01-01T00:00:00Z' WHERE approval_id = ?",
        (approval["approval_id"],),
    )
    conn.commit()
    conn.close()

    with pytest.raises(ApprovalError) as excinfo:
        service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert excinfo.value.http_status == 409
    assert service.get(approval["approval_id"])["status"] == "EXPIRED"


def test_analyst_cannot_approve(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    with pytest.raises(ApprovalError) as excinfo:
        service.decide(approval["approval_id"], True, actor="junior.analyst", role="analyst")
    assert excinfo.value.http_status == 403
    assert service.get(approval["approval_id"])["status"] == "PENDING_APPROVAL"


def test_supplier_order_execution_creates_real_record_and_verifies(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store, "Which products are at risk of a stock shortage?")
    action = investigation["proposed_actions"][0]
    assert action["action_type"] == "dolibarr.create_supplier_order"

    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    result = service.decide(approval["approval_id"], True, actor="arjun.mehta", role="finance_approver")

    assert result["approval"]["status"] == "EXECUTED"
    execution = result["execution"]
    assert execution["verification"]["verified"] is True
    checks = {c["check"]: c["passed"] for c in execution["verification"]["checks"]}
    assert checks["order_exists"] is True
    assert checks["supplier_matches"] is True
    assert checks["quantities_match"] is True
    assert checks["still_draft"] is True
    assert len(store["supplier_orders"]) == 1
    assert store["supplier_orders"][0]["supplier_id"] == 4


def test_proposal_is_idempotent(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    first = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    second = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    assert first["approval_id"] == second["approval_id"]
