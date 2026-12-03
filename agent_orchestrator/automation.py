"""
Proactive Deterministic Operations Watchdog & Automation Engine.
Polls both legacy systems without expensive LLM loops, detects new exceptions,
and stages HMAC-signed PENDING_APPROVAL plans when critical thresholds are breached.
Never mutates enterprise databases without manager approval.
State is persisted to the control DB to survive restarts.
"""
from typing import Any, Dict, List
import httpx

from .control_db import get_conn, get_automation_state, record_audit, set_automation_state, utc_now
from .copilot import run_copilot_query
from .legacy_intelligence import compute_exception_queue


def _get_state() -> Dict[str, Any]:
    """Load persistent automation state from DB."""
    state = get_automation_state()
    return {
        "enabled": state.get("enabled", "false").lower() == "true",
        "last_sweep_at": state.get("last_sweep_at"),
        "sweeps_run": int(state.get("sweeps_run", "0")),
        "last_exceptions_detected": int(state.get("last_exceptions_detected", "0")),
        "last_staged_approvals": state.get("last_staged_approvals", []),
    }


def _save_state(full_state: Dict[str, Any]) -> None:
    """Persist automation state to DB."""
    state = _get_state()
    state.update(full_state)
    for k, v in state.items():
        set_automation_state(k, v)



async def run_automation_sweep(orders_url: str, support_url: str, actor: str = "automation-watchdog") -> Dict[str, Any]:
    # Ensure we have a DB row for sweep lock to prevent concurrent sweeps
    conn = get_conn()
    try:
        # Simple advisory lock via a single-row transaction
        conn.execute("""
            INSERT OR IGNORE INTO automation_state (state_key, state_value, updated_at)
            VALUES ('sweep_lock', '0', ?)
        """, (utc_now(),))
        # Try to acquire lock
        lock_row = conn.execute(
            "SELECT state_value FROM automation_state WHERE state_key = 'sweep_lock'"
        ).fetchone()
        if lock_row and lock_row["state_value"] == "1":
            # Another sweep is in progress
            conn.close()
            return {
                "status": "SWEEP_SKIPPED_DUE_TO_CONCURRENT_RUN",
                "state": _get_state(),
            }
        conn.execute("UPDATE automation_state SET state_value = '1' WHERE state_key = 'sweep_lock'")
        conn.commit()
    finally:
        conn.close()

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            delayed = (await client.get(f"{orders_url}/shipments/delayed")).json().get("delayed_shipments", [])
            low_stock_resp = await client.get(f"{orders_url}/inventory/low-stock")
            low_stock = low_stock_resp.json().get("low_stock_items", [])
            reorders_resp = await client.get(f"{orders_url}/reorders")
            reorders = reorders_resp.json().get("reorders", [])
            tickets_resp = await client.get(f"{support_url}/tickets")
            tickets = tickets_resp.json().get("tickets", [])

        conn = get_conn()
        pending_aprs = conn.execute(
            "SELECT workflow_name, summary FROM approvals WHERE status = 'PENDING_APPROVAL'"
        ).fetchall()
        conn.close()

        exceptions = compute_exception_queue(delayed, low_stock, reorders, tickets, len(pending_aprs))
        critical_ex = [e for e in exceptions if e.get("severity") in {"CRITICAL", "HIGH"}]

        staged: List[str] = []
        already_pending_sla = any(r["workflow_name"] == "resolve_delayed_shipment_sla_workflow" for r in pending_aprs)
        if critical_ex and not already_pending_sla:
            sla_ex = next((e for e in critical_ex if e.get("type") == "SLA_BREACH_RISK"), None)
            if sla_ex:
                query = sla_ex.get("recommended_query") or (
                    f"Resolve delayed shipment {sla_ex.get('shipment_id', 'SHP-9042')}: "
                    f"escalate open tickets and issue SLA credits"
                )
                res = await run_copilot_query(query, requested_by=actor)
                if res.get("pending_approval"):
                    staged.append(res["pending_approval"]["approval_id"])

        now = utc_now()
        new_state = {
            "enabled": True,
            "last_sweep_at": now,
            "sweeps_run": _get_state()["sweeps_run"] + 1,
            "last_exceptions_detected": len(exceptions),
            "last_staged_approvals": staged,
        }
        _save_state(new_state)
        # Release lock
        conn = get_conn()
        conn.execute("UPDATE automation_state SET state_value = '0' WHERE state_key = 'sweep_lock'")
        conn.commit()
        conn.close()

        record_audit(
            actor,
            "automation",
            "automation.sweep",
            "cross-system",
            "OK",
            {"exceptions": len(exceptions), "staged_approvals": staged},
        )
        return {
            "status": "SWEEP_COMPLETE",
            "timestamp": now,
            "exceptions_detected": len(exceptions),
            "staged_approvals": staged,
            "state": _get_state(),
        }
    except Exception as e:
        # Ensure lock is released
        conn = get_conn()
        conn.execute("UPDATE automation_state SET state_value = '0' WHERE state_key = 'sweep_lock'")
        conn.commit()
        conn.close()
        raise


def toggle_automation(enabled: bool, actor: str) -> Dict[str, Any]:
    """Enable/disable automation watchdog with persistence."""
    set_automation_state("enabled", str(enabled))
    new_state = _get_state()
    record_audit(actor, "automation", "automation.toggle", "watchdog", "OK", {"enabled": enabled})
    return {"status": "OK", "automation": new_state}


def get_automation_status() -> Dict[str, Any]:
    """Return current automation state from persistent storage."""
    return {"automation": _get_state()}
