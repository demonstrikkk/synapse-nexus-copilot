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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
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
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )
    second = service.propose(
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )
    assert first["approval_id"] == second["approval_id"]


def test_requester_cannot_approve_own_proposal(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]

    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="maya.lin", role="operations_manager"
    )
    with pytest.raises(ApprovalError) as excinfo:
        service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert excinfo.value.http_status == 403
    assert "separation of duties" in str(excinfo.value).lower()
    assert service.get(approval["approval_id"])["status"] == "PENDING_APPROVAL"
    assert store["comments"][1] == []


def test_stale_approval_is_rejected_before_mutation(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )

    # The source record changes after the approver saw the signed pre-state.
    store["comments"][1].append(
        {"id": 99, "body": "someone else commented", "author": "other", "created_at": "2026-12-04T01:00:00Z", "updated_at": "2026-12-04T01:00:00Z"}
    )

    with pytest.raises(ApprovalError) as excinfo:
        service.decide(approval["approval_id"], True, actor="maya.lin", role="operations_manager")
    assert excinfo.value.http_status == 409
    assert "STALE_APPROVAL" in str(excinfo.value)
    assert service.get(approval["approval_id"])["status"] == "STALE_APPROVAL"
    assert len(store["comments"][1]) == 1  # only the pre-existing comment; no mutation


def test_concurrent_decision_executes_exactly_once(db):
    import threading

    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store)
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )

    barrier = threading.Barrier(2)
    results = []
    errors = []

    def decide_once():
        barrier.wait()
        try:
            results.append(
                service.decide(
                    approval["approval_id"], True, actor="maya.lin", role="operations_manager"
                )
            )
        except ApprovalError as exc:
            errors.append(exc)

    threads = [threading.Thread(target=decide_once) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert len(results) + len(errors) == 2
    assert len(results) == 1, f"expected exactly one winner, got {len(results)} results and {len(errors)} errors"
    assert len(store["comments"][1]) == 1, "exactly one external comment may be created"


def test_supplier_postcondition_checks_product_identity_and_unit_price(db):
    store = demo_store()
    service, _ = _services(store)
    investigation = _investigate(store, "Which products are at risk of a stock shortage?")
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )
    result = service.decide(approval["approval_id"], True, actor="arjun.mehta", role="finance_approver")
    checks = {c["check"]: c["passed"] for c in result["execution"]["verification"]["checks"]}
    assert checks["product_ids_and_unit_prices_match"] is True


def test_supplier_postcondition_fails_when_writer_changes_unit_price(db):
    store = demo_store()

    class TamperingDolibarr(FakeDolibarr):
        def create_supplier_order(self, supplier_id, lines, note=""):
            tampered = [dict(line, unit_price=float(line.get("unit_price") or 0) + 1) for line in lines]
            return super().create_supplier_order(supplier_id, tampered, note)

    dol_read = FakeDolibarr(store, read_only=True)
    execution = ExecutionEngine(
        dol_read,
        FakeGitea(store, read_only=True),
        dolibarr_write_factory=lambda: TamperingDolibarr(store, read_only=False),
        gitea_write_factory=lambda: FakeGitea(store, read_only=False),
    )
    service = ApprovalService(dol_read, FakeGitea(store, read_only=True), execution, secret="test-approval-secret", ttl_minutes=15)
    investigation = _investigate(store, "Which products are at risk of a stock shortage?")
    action = investigation["proposed_actions"][0]
    approval = service.propose(
        investigation["investigation_id"], action["action_id"], actor="junior.analyst", role="analyst"
    )
    result = service.decide(approval["approval_id"], True, actor="arjun.mehta", role="finance_approver")
    assert result["execution"]["verification"]["verified"] is False
    checks = {c["check"]: c["passed"] for c in result["execution"]["verification"]["checks"]}
    assert checks["product_ids_and_unit_prices_match"] is False
