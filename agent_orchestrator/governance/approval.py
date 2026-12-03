"""Governed execution of approved actions.

Approval records are canonicalised, hashed and HMAC-signed. Execution re-fetches
the target record *after* the mutation and compares it with the approved
expectation. A 2xx response alone is never treated as success.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from ..control_db import get_conn, record_audit, utc_now
from ..integrations.dolibarr_client import DolibarrClient, DolibarrError
from ..integrations.gitea_client import GiteaClient, GiteaError
from ..persistence import repository

APPROVER_ROLES: Dict[str, set] = {
    "dolibarr.create_supplier_order": {"finance_approver", "operations_manager", "admin"},
    "gitea.comment_issue": {"operations_manager", "admin"},
}

SUPPORTED_ACTIONS = set(APPROVER_ROLES)


class ApprovalError(RuntimeError):
    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.http_status = http_status


def canonical_hash(payload: Any) -> str:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sign(secret: str, action_hash: str) -> str:
    return hmac.new(secret.encode("utf-8"), action_hash.encode("utf-8"), hashlib.sha256).hexdigest()


class ExecutionEngine:
    """Runs one approved action and verifies the resulting external state."""

    def __init__(
        self,
        dolibarr_read: DolibarrClient,
        gitea_read: Optional[GiteaClient],
        *,
        dolibarr_write_factory: Optional[Callable[[], DolibarrClient]] = None,
        gitea_write_factory: Optional[Callable[[], GiteaClient]] = None,
    ):
        self.dolibarr_read = dolibarr_read
        self.gitea_read = gitea_read
        self.dolibarr_write_factory = dolibarr_write_factory
        self.gitea_write_factory = gitea_write_factory

    def execute(self, approval: Dict[str, Any]) -> Dict[str, Any]:
        execution_id = approval["execution_id"]
        action = (approval.get("planned_actions") or [{}])[0]
        action_type = action.get("action_type", "")

        existing = self._existing_execution(approval["approval_id"])
        if existing and existing["status"] in {"SUCCEEDED", "FAILED"}:
            return existing

        self._upsert_execution(execution_id, approval, "RUNNING", [], {})
        self._event(execution_id, "execution.started", {"action_type": action_type, "target": action.get("target_record")})

        steps: List[Dict[str, Any]] = []
        verification: Dict[str, Any] = {}
        try:
            if action_type == "dolibarr.create_supplier_order":
                result, verification = self._create_supplier_order(action)
            elif action_type == "gitea.comment_issue":
                result, verification = self._comment_issue(action)
            else:
                raise ApprovalError(f"Unsupported action type '{action_type}'", 400)
        except (DolibarrError, GiteaError, ApprovalError) as exc:
            verification = {"verified": False, "error": str(exc), "checks": []}
            steps.append({"step": "mutation", "status": "FAILED", "detail": str(exc)})
            self._finish(execution_id, approval, "FAILED", steps, verification)
            self._event(execution_id, "execution.failed", {"error": str(exc)})
            return self._load_execution(execution_id)

        verified = bool(verification.get("verified"))
        steps.append({"step": "mutation", "status": "SUCCEEDED", "detail": result})
        steps.append({"step": "verification", "status": "SUCCEEDED" if verified else "FAILED", "detail": verification})
        repository.record_action_receipt(
            execution_id=execution_id,
            action_type=action_type,
            target_system=action.get("target_system", ""),
            target_record=str(action.get("target_record", "")),
            request=action.get("parameters", {}),
            response=result if isinstance(result, dict) else {"result": result},
            verified=verified,
            verification=verification,
        )
        self._finish(execution_id, approval, "SUCCEEDED" if verified else "FAILED", steps, verification)
        self._event(
            execution_id,
            "verification.completed" if verified else "execution.failed",
            verification,
        )
        return self._load_execution(execution_id)

    # --------------------------------------------------------------- Dolibarr
    def _create_supplier_order(self, action: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
        if not self.dolibarr_write_factory:
            raise ApprovalError("Dolibarr write credentials are not configured; execution is blocked.", 409)
        params = action.get("parameters") or {}
        supplier_id = params.get("supplier_id")
        lines = params.get("lines") or []
        if not supplier_id or not lines:
            raise ApprovalError("A supplier order needs a supplier and at least one product line.", 400)

        supplier = self.dolibarr_read.get_customer(supplier_id)
        if not supplier.get("is_supplier"):
            raise ApprovalError(f"Third party {supplier_id} is not a supplier.", 400)

        line_checks = []
        for row in lines:
            product_id = row.get("product_id")
            if not product_id:
                raise ApprovalError("Every supplier-order line needs a product_id.", 400)
            product = self.dolibarr_read.get_product(product_id)
            line_checks.append(
                {
                    "product_id": product_id,
                    "product_ref": product.get("ref"),
                    "qty": row.get("qty"),
                    "stock_before": product.get("stock"),
                }
            )

        writer = self.dolibarr_write_factory()
        created = writer.create_supplier_order(
            supplier_id=int(supplier_id),
            lines=lines,
            note=str(params.get("note") or ""),
        )
        order_id = created.get("id")
        if not order_id:
            raise ApprovalError("Dolibarr accepted the request but returned no supplier order id.", 502)

        fresh = self.dolibarr_read.get_supplier_order(order_id)
        expected_qty = sorted(float(row.get("qty") or 0) for row in lines)
        actual_qty = sorted(float(row.get("qty") or 0) for row in fresh.get("lines") or [])
        checks = [
            {
                "check": "order_exists",
                "passed": fresh.get("id") == order_id,
                "expected": order_id,
                "actual": fresh.get("id"),
            },
            {
                "check": "supplier_matches",
                "passed": fresh.get("supplier_id") == int(supplier_id),
                "expected": int(supplier_id),
                "actual": fresh.get("supplier_id"),
            },
            {
                "check": "line_count_matches",
                "passed": len(fresh.get("lines") or []) == len(lines),
                "expected": len(lines),
                "actual": len(fresh.get("lines") or []),
            },
            {
                "check": "quantities_match",
                "passed": expected_qty == actual_qty,
                "expected": expected_qty,
                "actual": actual_qty,
            },
            {
                "check": "still_draft",
                "passed": int(fresh.get("status_code", -99)) == 0,
                "expected": 0,
                "actual": fresh.get("status_code"),
            },
        ]
        return (
            {
                "supplier_order_id": order_id,
                "supplier_order_ref": fresh.get("ref"),
                "supplier_id": int(supplier_id),
                "status": fresh.get("status"),
            },
            {
                "verified": all(c["passed"] for c in checks),
                "checks": checks,
                "pre_state": {"supplier": supplier.get("name"), "lines": line_checks},
                "post_state": {
                    "id": fresh.get("id"),
                    "ref": fresh.get("ref"),
                    "supplier_id": fresh.get("supplier_id"),
                    "lines": len(fresh.get("lines") or []),
                    "status": fresh.get("status"),
                },
                "verification_method": "fresh GET /api/index.php/supplier_orders/{id} and /supplier_orders/{id}/lines",
            },
        )

    # ------------------------------------------------------------------ Gitea
    def _comment_issue(self, action: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[str, Any]]:
        if not self.gitea_read:
            raise ApprovalError("Gitea is not configured.", 409)
        if not self.gitea_write_factory:
            raise ApprovalError("Gitea write token is not configured; execution is blocked.", 409)
        params = action.get("parameters") or {}
        number = int(params.get("number") or action.get("target_record") or 0)
        body = str(params.get("body") or "")
        if not number:
            raise ApprovalError("An issue number is required.", 400)
        if not body.strip():
            raise ApprovalError("A comment body is required.", 400)

        before = self.gitea_read.get_issue(number)
        before_comments = self.gitea_read.list_comments(number)

        writer = self.gitea_write_factory()
        created = writer.create_comment(number, body)

        after = self.gitea_read.get_issue(number)
        after_comments = self.gitea_read.list_comments(number)
        created_id = created.get("id")
        matching = [c for c in after_comments if c.get("id") == created_id]
        checks = [
            {
                "check": "issue_still_exists",
                "passed": after.get("number") == number,
                "expected": number,
                "actual": after.get("number"),
            },
            {
                "check": "comment_count_increased",
                "passed": len(after_comments) == len(before_comments) + 1,
                "expected": len(before_comments) + 1,
                "actual": len(after_comments),
            },
            {
                "check": "comment_body_matches",
                "passed": bool(matching) and matching[0].get("body", "").strip() == body.strip(),
                "expected": body.strip()[:120],
                "actual": (matching[0].get("body", "").strip()[:120] if matching else ""),
            },
        ]
        return (
            {"issue_number": number, "comment_id": created_id, "comments": len(after_comments)},
            {
                "verified": all(c["passed"] for c in checks),
                "checks": checks,
                "pre_state": {
                    "number": before.get("number"),
                    "state": before.get("state"),
                    "comments": len(before_comments),
                },
                "post_state": {
                    "number": after.get("number"),
                    "state": after.get("state"),
                    "comments": len(after_comments),
                },
                "verification_method": "fresh GET /api/v1/repos/{owner}/{repo}/issues/{number} and /comments",
            },
        )

    # ------------------------------------------------------------- persistence
    def _existing_execution(self, approval_id: str) -> Optional[Dict[str, Any]]:
        conn = get_conn()
        row = conn.execute(
            "SELECT execution_id FROM workflow_executions WHERE approval_id = ? ORDER BY created_at DESC LIMIT 1",
            (approval_id,),
        ).fetchone()
        conn.close()
        if not row:
            return None
        return self._load_execution(row["execution_id"])

    def _upsert_execution(self, execution_id: str, approval: Dict[str, Any], status: str, steps: List[Dict[str, Any]], verification: Dict[str, Any]) -> None:
        conn = get_conn()
        now = utc_now()
        existing = conn.execute("SELECT execution_id FROM workflow_executions WHERE execution_id = ?", (execution_id,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE workflow_executions SET status = ?, steps_json = ?, verification_json = ?, updated_at = ? WHERE execution_id = ?",
                (status, json.dumps(steps, default=str), json.dumps(verification, default=str), now, execution_id),
            )
        else:
            conn.execute(
                "INSERT INTO workflow_executions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    execution_id,
                    approval.get("investigation_id"),
                    approval["approval_id"],
                    (approval.get("planned_actions") or [{}])[0].get("action_type", "unknown"),
                    status,
                    json.dumps(steps, default=str),
                    json.dumps(verification, default=str),
                    now,
                    now,
                ),
            )
        conn.commit()
        conn.close()

    def _finish(self, execution_id: str, approval: Dict[str, Any], status: str, steps: List[Dict[str, Any]], verification: Dict[str, Any]) -> None:
        self._upsert_execution(execution_id, approval, status, steps, verification)

    def _load_execution(self, execution_id: str) -> Dict[str, Any]:
        conn = get_conn()
        row = conn.execute("SELECT * FROM workflow_executions WHERE execution_id = ?", (execution_id,)).fetchone()
        conn.close()
        if not row:
            return {"execution_id": execution_id, "status": "UNKNOWN"}
        return {
            "execution_id": row["execution_id"],
            "investigation_id": row["investigation_id"],
            "approval_id": row["approval_id"],
            "action_type": row["workflow_name"],
            "status": row["status"],
            "steps": json.loads(row["steps_json"]),
            "verification": json.loads(row["verification_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _event(self, execution_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        conn = get_conn()
        seq = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM execution_events WHERE execution_id = ?", (execution_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO execution_events VALUES (?, ?, ?, ?, ?, ?)",
            (f"EEV-{uuid.uuid4().hex[:10].upper()}", execution_id, seq, event_type, utc_now(), json.dumps(payload, default=str)),
        )
        conn.commit()
        conn.close()


class ApprovalService:
    def __init__(
        self,
        dolibarr_read: DolibarrClient,
        gitea_read: Optional[GiteaClient],
        execution: ExecutionEngine,
        *,
        secret: str,
        ttl_minutes: int = 15,
    ):
        self.dolibarr_read = dolibarr_read
        self.gitea_read = gitea_read
        self.execution = execution
        self.secret = secret
        self.ttl_minutes = ttl_minutes

    def propose(self, investigation_id: str, action_id: str, *, actor: str, role: str) -> Dict[str, Any]:
        investigation = self._load_investigation(investigation_id)
        actions = investigation.get("proposed_actions") or []
        action = next((a for a in actions if a.get("action_id") == action_id), None)
        if not action:
            raise ApprovalError(f"Action '{action_id}' is not part of investigation {investigation_id}.", 404)
        action_type = action.get("action_type", "")
        if action_type not in SUPPORTED_ACTIONS:
            raise ApprovalError(f"Action type '{action_type}' is not executable by the governance layer.", 400)

        pre_state = self._pre_state(action)
        expected = self._expected_after(action)
        # The observed pre-state is part of the signed payload, not just its
        # hash: the approver must be able to see exactly what the system looked
        # like when the proposal was made, and the signature must cover it.
        canonical = {
            "investigation_id": investigation_id,
            "action": action,
            "pre_state": pre_state,
            "pre_state_hash": canonical_hash(pre_state),
            "expected_after": expected,
            "data_version": "v4",
        }
        action_hash = canonical_hash(canonical)
        signature = sign(self.secret, action_hash)
        idempotency_key = f"{investigation_id}:{action_hash}"

        conn = get_conn()
        existing = conn.execute("SELECT * FROM approvals WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        conn.close()
        if existing:
            return self._row(existing)

        approval_id = f"APR-{uuid.uuid4().hex[:10].upper()}"
        execution_id = f"EXE-{uuid.uuid4().hex[:10].upper()}"
        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=self.ttl_minutes)
        summary = (
            f"{action_type} on {action.get('target_system')} record {action.get('target_record')}: "
            f"{action.get('rationale', '')}".strip()
        )
        conn = get_conn()
        conn.execute(
            "INSERT INTO approvals "
            "(approval_id, execution_id, investigation_id, workflow_name, requested_by, approved_by, approver_role, "
            "summary, planned_actions_json, action_hash, approval_signature, data_version, idempotency_key, status, "
            "expires_at, created_at, decided_at, canonical_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                approval_id,
                execution_id,
                investigation_id,
                action_type,
                actor,
                None,
                None,
                summary,
                json.dumps([action], default=str),
                action_hash,
                signature,
                "v4",
                idempotency_key,
                "PENDING_APPROVAL",
                expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                None,
                json.dumps(canonical, default=str),
            ),
        )
        conn.commit()
        conn.close()
        record_audit(actor, role, "approval.requested", approval_id, "PENDING", {"action_type": action_type})
        return self.get(approval_id)

    def decide(self, approval_id: str, approve: bool, *, actor: str, role: str) -> Dict[str, Any]:
        record = self.get(approval_id)
        if record["status"] in {"EXECUTED", "EXECUTION_FAILED"}:
            execution = self.execution._existing_execution(approval_id)
            return {"approval": record, "execution": execution, "duplicate": True}
        if record["status"] == "APPROVED":
            execution = self.execution._existing_execution(approval_id)
            if execution and execution.get("status") in {"SUCCEEDED", "FAILED"}:
                return {"approval": record, "execution": execution, "duplicate": True}
        if record["status"] in {"REJECTED", "EXPIRED", "TAMPERED"}:
            raise ApprovalError(f"Approval {approval_id} is {record['status']} and can no longer be decided.", 409)

        if record["expires_at"] < utc_now():
            self._set_status(approval_id, "EXPIRED", actor, role)
            raise ApprovalError(f"Approval {approval_id} expired at {record['expires_at']}.", 409)

        action_type = record["planned_actions"][0].get("action_type", "")
        if role not in APPROVER_ROLES.get(action_type, set()):
            record_audit(actor, role, "approval.decided", approval_id, "FORBIDDEN", {"action_type": action_type})
            raise ApprovalError(f"Role '{role}' cannot approve {action_type}.", 403)

        canonical = record.get("canonical") or {}
        if (
            canonical_hash(canonical) != record["action_hash"]
            or canonical.get("action") != record["planned_actions"][0]
            or not hmac.compare_digest(sign(self.secret, record["action_hash"]), record["approval_signature"])
        ):
            self._set_status(approval_id, "TAMPERED", actor, role)
            raise ApprovalError("Approval payload or signature failed verification.", 409)

        if not approve:
            self._set_status(approval_id, "REJECTED", actor, role)
            record_audit(actor, role, "approval.decided", approval_id, "REJECTED", {})
            return {"approval": self.get(approval_id), "execution": None, "duplicate": False}

        self._set_status(approval_id, "APPROVED", actor, role)
        execution = self.execution.execute(self.get(approval_id))
        final_status = "EXECUTED" if execution.get("status") == "SUCCEEDED" else "EXECUTION_FAILED"
        conn = get_conn()
        conn.execute("UPDATE approvals SET status = ? WHERE approval_id = ?", (final_status, approval_id))
        conn.commit()
        conn.close()
        record_audit(actor, role, "approval.decided", approval_id, final_status, {"execution_id": execution.get("execution_id")})
        return {"approval": self.get(approval_id), "execution": execution, "duplicate": False}

    def get(self, approval_id: str) -> Dict[str, Any]:
        conn = get_conn()
        row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        conn.close()
        if not row:
            raise ApprovalError(f"Approval {approval_id} not found.", 404)
        return self._row(row)

    def list(self) -> List[Dict[str, Any]]:
        conn = get_conn()
        rows = conn.execute("SELECT * FROM approvals ORDER BY created_at DESC").fetchall()
        conn.close()
        return [self._row(row) for row in rows]

    # ---------------------------------------------------------------- helpers
    def _load_investigation(self, investigation_id: str) -> Dict[str, Any]:
        conn = get_conn()
        row = conn.execute("SELECT data_json FROM investigations WHERE investigation_id = ?", (investigation_id,)).fetchone()
        conn.close()
        if not row:
            raise ApprovalError(f"Investigation {investigation_id} not found.", 404)
        return json.loads(row["data_json"])

    def _pre_state(self, action: Dict[str, Any]) -> Dict[str, Any]:
        action_type = action.get("action_type", "")
        params = action.get("parameters") or {}
        if action_type == "dolibarr.create_supplier_order":
            supplier_id = params.get("supplier_id")
            if not supplier_id:
                raise ApprovalError("Supplier order action has no supplier.", 400)
            supplier = self.dolibarr_read.get_customer(supplier_id)
            if not supplier.get("is_supplier"):
                raise ApprovalError(f"Third party {supplier_id} is not a supplier.", 400)
            lines = []
            for row in params.get("lines") or []:
                product = self.dolibarr_read.get_product(row.get("product_id"))
                lines.append(
                    {
                        "product_id": product.get("id"),
                        "product_ref": product.get("ref"),
                        "qty": row.get("qty"),
                        "stock": product.get("stock"),
                        "reorder_level": product.get("reorder_level"),
                    }
                )
            return {"supplier": supplier.get("name"), "supplier_id": supplier.get("id"), "lines": lines}
        if action_type == "gitea.comment_issue":
            if not self.gitea_read:
                raise ApprovalError("Gitea is not configured.", 409)
            number = int(params.get("number") or action.get("target_record"))
            issue = self.gitea_read.get_issue(number)
            comments = self.gitea_read.list_comments(number)
            return {
                "number": issue.get("number"),
                "state": issue.get("state"),
                "labels": issue.get("labels"),
                "comments": len(comments),
            }
        raise ApprovalError(f"Cannot compute pre-state for '{action_type}'.", 400)

    def _expected_after(self, action: Dict[str, Any]) -> Dict[str, Any]:
        params = action.get("parameters") or {}
        if action.get("action_type") == "dolibarr.create_supplier_order":
            return {
                "supplier_id": params.get("supplier_id"),
                "lines": params.get("lines"),
                "status_code": 0,
            }
        return {
            "number": params.get("number"),
            "comment_added": True,
        }

    def _set_status(self, approval_id: str, status: str, actor: str, role: str) -> None:
        conn = get_conn()
        conn.execute(
            "UPDATE approvals SET status = ?, approved_by = ?, approver_role = ?, decided_at = ? WHERE approval_id = ?",
            (status, actor, role, utc_now(), approval_id),
        )
        conn.commit()
        conn.close()

    def _row(self, row: Any) -> Dict[str, Any]:
        planned = json.loads(row["planned_actions_json"])
        canonical = json.loads(row["canonical_json"] or "{}")
        return {
            "approval_id": row["approval_id"],
            "execution_id": row["execution_id"],
            "investigation_id": row["investigation_id"],
            "workflow_name": row["workflow_name"],
            "requested_by": row["requested_by"],
            "approved_by": row["approved_by"],
            "approver_role": row["approver_role"],
            "summary": row["summary"],
            "planned_actions": planned,
            "action_hash": row["action_hash"],
            "approval_signature": row["approval_signature"],
            "data_version": row["data_version"],
            "idempotency_key": row["idempotency_key"],
            "status": row["status"],
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
            "decided_at": row["decided_at"],
            "pre_state": canonical.get("pre_state", {}),
            "expected_after": canonical.get("expected_after", {}),
            "required_roles": sorted(
                APPROVER_ROLES.get((planned[0] or {}).get("action_type", ""), set())
            ),
            "canonical": canonical,
        }

    def _reconstruct_pre_state(self, planned: List[Dict[str, Any]]) -> Dict[str, Any]:
        # Retained for API compatibility with older rows created before the
        # canonical payload column existed.
        try:
            return self._pre_state(planned[0]) if planned else {}
        except Exception:
            return {}

    def _reconstruct_expected(self, planned: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._expected_after(planned[0]) if planned else {}
