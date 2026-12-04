"""
Synapse Control Plane Persistence Layer (SQLite WAL + Foreign Keys + Schema Versioning).
"""
import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from .auth import hash_password
from .config import get_settings

DEFAULT_CONTROL_DB = Path(__file__).resolve().parents[1] / "data" / "synapse_control.db"

# Explicit, monotonic schema history. Each version is applied once and recorded;
# the previous code recorded only 3 and 4 while comments described later
# migrations, which made an audit of the database misleading.
SCHEMA_VERSION = 11


def get_control_db_path() -> Path:
    env_p = os.environ.get("SYNAPSE_CONTROL_DB_PATH")
    return Path(env_p) if env_p else DEFAULT_CONTROL_DB


def get_conn() -> sqlite3.Connection:
    p = get_control_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_json(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def init_control_db() -> None:
    conn = get_conn()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS integrations (
            integration_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            version TEXT NOT NULL,
            transport TEXT NOT NULL,
            status TEXT NOT NULL,
            capabilities_json TEXT NOT NULL,
            allowed_operations_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS candidate_routes (
            route_id TEXT PRIMARY KEY,
            service TEXT NOT NULL,
            method TEXT NOT NULL,
            path TEXT NOT NULL,
            handler TEXT NOT NULL,
            docstring TEXT NOT NULL,
            status TEXT NOT NULL,
            approved_by TEXT,
            discovered_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS investigations (
            investigation_id TEXT PRIMARY KEY,
            query TEXT NOT NULL,
            intent TEXT NOT NULL,
            headline TEXT NOT NULL,
            answer TEXT NOT NULL,
            status TEXT NOT NULL,
            confidence REAL NOT NULL,
            data_json TEXT NOT NULL,
            limitations_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS findings (
            finding_id TEXT PRIMARY KEY,
            investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id) ON DELETE CASCADE,
            finding_type TEXT NOT NULL,
            fact_category TEXT NOT NULL,
            severity TEXT NOT NULL,
            claim TEXT NOT NULL,
            risk_score REAL NOT NULL,
            risk_breakdown_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS evidence_records (
            evidence_id TEXT PRIMARY KEY,
            investigation_id TEXT NOT NULL REFERENCES investigations(investigation_id) ON DELETE CASCADE,
            source_system TEXT NOT NULL,
            source_endpoint TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            retrieved_at TEXT NOT NULL,
            source_updated_at TEXT,
            freshness TEXT NOT NULL,
            retrieval_status TEXT NOT NULL,
            provenance TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            observed_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS approvals (
            approval_id TEXT PRIMARY KEY,
            execution_id TEXT NOT NULL,
            investigation_id TEXT,
            workflow_name TEXT NOT NULL,
            requested_by TEXT NOT NULL,
            approved_by TEXT,
            approver_role TEXT,
            summary TEXT NOT NULL,
            planned_actions_json TEXT NOT NULL,
            action_hash TEXT NOT NULL,
            approval_signature TEXT NOT NULL,
            data_version TEXT NOT NULL,
            idempotency_key TEXT UNIQUE NOT NULL,
            status TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            decided_at TEXT
        );

        CREATE TABLE IF NOT EXISTS workflow_executions (
            execution_id TEXT PRIMARY KEY,
            investigation_id TEXT,
            approval_id TEXT REFERENCES approvals(approval_id),
            workflow_name TEXT NOT NULL,
            status TEXT NOT NULL,
            steps_json TEXT NOT NULL,
            verification_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS execution_events (
            event_id TEXT PRIMARY KEY,
            execution_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_events (
            audit_id TEXT PRIMARY KEY,
            actor TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            resource TEXT NOT NULL,
            outcome TEXT NOT NULL,
            details_json TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            prev_hash TEXT NOT NULL DEFAULT '',
            entry_hash TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS automation_state (
            state_key TEXT PRIMARY KEY,
            state_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        -- ── v4: real external integrations ─────────────────────────────────
        CREATE TABLE IF NOT EXISTS integration_configs (
            integration_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            base_url TEXT NOT NULL,
            auth_mode TEXT NOT NULL,
            read_only INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL,
            last_checked_at TEXT,
            details_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS synapse_builds (
            build_id TEXT PRIMARY KEY,
            integration_id TEXT NOT NULL,
            cli_version TEXT NOT NULL,
            mode TEXT NOT NULL,
            provider TEXT,
            model TEXT,
            project_dir TEXT NOT NULL,
            server_name TEXT,
            status TEXT NOT NULL,
            exit_code INTEGER,
            generated_path TEXT,
            tool_count INTEGER NOT NULL DEFAULT 0,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            stdout TEXT,
            stderr TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS generated_tools (
            build_id TEXT NOT NULL REFERENCES synapse_builds(build_id) ON DELETE CASCADE,
            tool_name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            input_schema_json TEXT NOT NULL DEFAULT '{}',
            server_path TEXT NOT NULL,
            discovered_at TEXT NOT NULL,
            PRIMARY KEY (build_id, tool_name)
        );

        CREATE TABLE IF NOT EXISTS entity_mappings (
            mapping_id TEXT PRIMARY KEY,
            nexus_entity TEXT NOT NULL,
            dolibarr_ref TEXT,
            gitea_ref TEXT,
            method TEXT NOT NULL,
            confidence REAL NOT NULL,
            verified INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (nexus_entity, dolibarr_ref, gitea_ref)
        );

        CREATE TABLE IF NOT EXISTS model_invocations (
            invocation_id TEXT PRIMARY KEY,
            investigation_id TEXT,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            purpose TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            response_hash TEXT,
            latency_ms REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            error TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS investigation_steps (
            step_id TEXT PRIMARY KEY,
            investigation_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            capability TEXT NOT NULL,
            arguments_json TEXT NOT NULL,
            status TEXT NOT NULL,
            latency_ms REAL NOT NULL DEFAULT 0,
            evidence_id TEXT,
            error TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS action_receipts (
            receipt_id TEXT PRIMARY KEY,
            execution_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            target_system TEXT NOT NULL,
            target_record TEXT NOT NULL,
            request_json TEXT NOT NULL,
            response_json TEXT NOT NULL,
            verified INTEGER NOT NULL,
            verification_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS investigation_events (
            event_id TEXT PRIMARY KEY,
            investigation_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            event_type TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE (investigation_id, sequence)
        );

        CREATE TABLE IF NOT EXISTS integration_health (
            integration_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            latency_ms REAL NOT NULL DEFAULT 0,
            checked_at TEXT NOT NULL,
            detail_json TEXT NOT NULL DEFAULT '{}'
        );

        -- v7: versioned capability adoption. Every tool a Synapse build
        -- records becomes a candidate; it stays disabled until its schema and
        -- permissions are explicitly reviewed. Existing investigations record
        -- the registry version they ran against.
        CREATE TABLE IF NOT EXISTS capability_registry (
            registry_version INTEGER NOT NULL,
            integration_id TEXT NOT NULL,
            capability_id TEXT NOT NULL,
            tool_name TEXT NOT NULL,
            system TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            input_schema_json TEXT NOT NULL DEFAULT '{}',
            provenance TEXT NOT NULL,
            build_id TEXT,
            enabled INTEGER NOT NULL DEFAULT 0,
            review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
            reviewed_by TEXT,
            reviewed_at TEXT,
            adopted_at TEXT NOT NULL,
            UNIQUE (registry_version, capability_id)
        );

        -- v8: a bootstrap administrator must change the first password.
        CREATE TABLE IF NOT EXISTS password_change_required (
            user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
            required_at TEXT NOT NULL
        );

        -- v9: explicit, inspectable cross-system relationships. This is the
        -- relational equivalent of an operational graph: every edge names both
        -- records, the method that justified it, and whether a human/contract
        -- verifies it. Candidate edges stay PENDING and never become VERIFIED
        -- merely because an investigation mentioned them.
        CREATE TABLE IF NOT EXISTS relationships (
            relationship_id TEXT PRIMARY KEY,
            source_system TEXT NOT NULL,
            source_object_type TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            target_system TEXT NOT NULL,
            target_object_type TEXT NOT NULL,
            target_record_id TEXT NOT NULL,
            relationship_type TEXT NOT NULL,
            match_method TEXT NOT NULL,
            verification_status TEXT NOT NULL,
            evidence TEXT NOT NULL DEFAULT '',
            investigation_id TEXT,
            last_verified_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (
                source_system, source_object_type, source_record_id,
                target_system, target_object_type, target_record_id,
                relationship_type
            )
        );

        CREATE INDEX IF NOT EXISTS idx_relationships_source
            ON relationships (source_system, source_record_id);
        CREATE INDEX IF NOT EXISTS idx_relationships_target
            ON relationships (target_system, target_record_id);
        CREATE INDEX IF NOT EXISTS idx_relationships_investigation
            ON relationships (investigation_id);

        -- v10: durable, deduplicated change events. Vendors push or an operator
        -- replays them; the ledger is the ordering authority so a retried
        -- delivery can never be counted twice or reordered silently.
        CREATE TABLE IF NOT EXISTS source_change_events (
            event_id TEXT PRIMARY KEY,
            dedup_key TEXT NOT NULL UNIQUE,
            source_system TEXT NOT NULL,
            source_object_type TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            change_type TEXT NOT NULL,
            occurred_at TEXT NOT NULL,
            received_at TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            delivery_id TEXT,
            status TEXT NOT NULL,
            payload TEXT NOT NULL DEFAULT '{}',
            impact TEXT NOT NULL DEFAULT '{}',
            refreshed_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_source_change_record
            ON source_change_events (source_system, source_record_id, sequence);
        CREATE INDEX IF NOT EXISTS idx_source_change_received
            ON source_change_events (received_at DESC);
        """
    )

    # v5: persist the exact canonical payload that was signed. Without this a
    # live re-read of the target record could make a legitimate approval look
    # tampered after an unrelated update.
    approval_columns = {row[1] for row in cur.execute("PRAGMA table_info(approvals)").fetchall()}
    if "canonical_json" not in approval_columns:
        cur.execute("ALTER TABLE approvals ADD COLUMN canonical_json TEXT NOT NULL DEFAULT '{}'")

    # v11: tamper-evident audit chain. Existing rows keep an empty hash; the
    # verifier reports a chain break at that boundary rather than pretending the
    # historical entries were chained.
    audit_columns = {row[1] for row in cur.execute("PRAGMA table_info(audit_events)").fetchall()}
    if "prev_hash" not in audit_columns:
        cur.execute("ALTER TABLE audit_events ADD COLUMN prev_hash TEXT NOT NULL DEFAULT ''")
    if "entry_hash" not in audit_columns:
        cur.execute("ALTER TABLE audit_events ADD COLUMN entry_hash TEXT NOT NULL DEFAULT ''")

    # v6: the vendor estate moved from ERPNext/Zammad to Dolibarr/Gitea. Rename
    # the stored cross-system identifiers so an audit reads truthfully.
    mapping_columns = {row[1] for row in cur.execute("PRAGMA table_info(entity_mappings)").fetchall()}
    if "erpnext_ref" in mapping_columns:
        cur.execute("ALTER TABLE entity_mappings RENAME COLUMN erpnext_ref TO dolibarr_ref")
    if "zammad_ref" in mapping_columns:
        cur.execute("ALTER TABLE entity_mappings RENAME COLUMN zammad_ref TO gitea_ref")

    if cur.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] == 0:
        cur.execute("INSERT INTO schema_migrations VALUES (3, ?)", (utc_now(),))
    for version in range(4, SCHEMA_VERSION + 1):
        cur.execute("INSERT OR IGNORE INTO schema_migrations VALUES (?, ?)", (version, utc_now()))

    settings = get_settings()
    if cur.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        now = utc_now()
        if settings.demo_seed:
            # Explicit, opt-in demonstration accounts. Never created by default.
            cur.executemany(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("USR-001", "maya.lin", "Maya Lin (Ops Manager)", "operations_manager", hash_password("ops-manager-2026"), now),
                    ("USR-002", "arjun.mehta", "Arjun Mehta (Finance Approver)", "finance_approver", hash_password("finance-2026"), now),
                    ("USR-003", "junior.analyst", "Alex Rivera (Analyst)", "analyst", hash_password("analyst-2026"), now),
                ],
            )
        elif settings.bootstrap_admin_username and settings.bootstrap_admin_password:
            # One-time administrator bootstrap. The account is forced to change
            # its password before it can be used for normal operation.
            admin_id = "USR-ADMIN"
            cur.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)",
                (
                    admin_id,
                    settings.bootstrap_admin_username,
                    settings.bootstrap_admin_name,
                    "admin",
                    hash_password(settings.bootstrap_admin_password),
                    now,
                ),
            )
            cur.execute(
                "INSERT INTO password_change_required VALUES (?, ?)",
                (admin_id, now),
            )

    legacy_sandbox = getattr(settings, "legacy_sandbox", False)
    if legacy_sandbox and cur.execute("SELECT COUNT(*) FROM integrations").fetchone()[0] == 0:
        # Retired sandbox descriptors. Only created when the legacy console is
        # explicitly enabled; the live product reads its estate from Synapse
        # builds and real vendor health instead.
        now = utc_now()
        cur.executemany(
            "INSERT INTO integrations VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("orders-auto", "Nexus Orders & Supply Chain ERP", "1.4.2", "stdio", "ACTIVE", json.dumps(["shipments.read", "orders.read", "customers.read", "inventory.read", "reorders.create"]), json.dumps(["read", "approved_write"]), now),
                ("support-auto", "Pulse Support Desk & SLA Engine", "2.1.0", "stdio", "ACTIVE", json.dumps(["tickets.read", "sla.read", "tickets.escalate", "credits.issue"]), json.dumps(["read", "approved_write"]), now),
                ("smart-workflows", "Synapse Composed Business Workflows", "2.0.0", "stdio", "ACTIVE", json.dumps(["sla.mitigate", "inventory.restock"]), json.dumps(["read", "approved_write"]), now),
            ],
        )

    conn.commit()
    conn.close()


def _audit_material(
    audit_id: str,
    actor: str,
    actor_role: str,
    action: str,
    resource: str,
    outcome: str,
    details_json: str,
    timestamp: str,
    prev_hash: str,
) -> str:
    return "|".join(
        [prev_hash, audit_id, actor, actor_role, action, resource, outcome, details_json, timestamp]
    )


def record_audit(actor: str, actor_role: str, action: str, resource: str, outcome: str, details: Dict[str, Any]) -> None:
    conn = get_conn()
    try:
        audit_id = f"AUD-{uuid.uuid4().hex[:8].upper()}"
        details_json = json.dumps(details, default=str)
        timestamp = utc_now()
        previous = conn.execute(
            "SELECT entry_hash FROM audit_events ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        prev_hash = previous["entry_hash"] if previous else ""
        material = _audit_material(
            audit_id, actor, actor_role, action, resource, outcome, details_json, timestamp, prev_hash
        )
        entry_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO audit_events "
            "(audit_id, actor, actor_role, action, resource, outcome, details_json, timestamp, prev_hash, entry_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                audit_id,
                actor,
                actor_role,
                action,
                resource,
                outcome,
                details_json,
                timestamp,
                prev_hash,
                entry_hash,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def verify_audit_chain(limit: int = 5000) -> Dict[str, Any]:
    """Recompute the audit hash chain and report the first broken link.

    Legacy rows written before the chain existed have an empty hash. They are
    returned as ``unchained`` rather than counted as verified.
    """
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM audit_events ORDER BY rowid ASC LIMIT ?", (max(1, min(limit, 50000)),)
        ).fetchall()
    finally:
        conn.close()

    expected_prev = ""
    checked = 0
    unchained = 0
    for row in rows:
        entry_hash = row["entry_hash"] or ""
        if not entry_hash:
            unchained += 1
            expected_prev = ""
            continue
        material = _audit_material(
            row["audit_id"],
            row["actor"],
            row["actor_role"],
            row["action"],
            row["resource"],
            row["outcome"],
            row["details_json"],
            row["timestamp"],
            row["prev_hash"],
        )
        recomputed = hashlib.sha256(material.encode("utf-8")).hexdigest()
        if row["prev_hash"] != expected_prev or recomputed != entry_hash:
            return {
                "intact": False,
                "checked": checked,
                "unchained": unchained,
                "broken_at": row["audit_id"],
                "reason": "prev_hash mismatch"
                if row["prev_hash"] != expected_prev
                else "entry hash mismatch",
            }
        expected_prev = entry_hash
        checked += 1

    return {
        "intact": True,
        "checked": checked,
        "unchained": unchained,
        "broken_at": None,
        "reason": None,
        "head": expected_prev,
    }


def get_automation_state() -> Dict[str, Any]:
    conn = get_conn()
    rows = conn.execute("SELECT state_key, state_value FROM automation_state").fetchall()
    conn.close()
    return {r["state_key"]: r["state_value"] for r in rows}


def set_automation_state(key: str, value: Any) -> None:
    conn = get_conn()
    now = utc_now()
    conn.execute(
        "INSERT OR REPLACE INTO automation_state VALUES (?, ?, ?)",
        (key, json.dumps(value, default=str), now),
    )
    conn.commit()
    conn.close()


def append_execution_event(execution_id: str, sequence: int, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_conn()
    ts = utc_now()
    event_id = f"EVT-{execution_id}-{sequence:03d}"
    conn.execute(
        "INSERT OR REPLACE INTO execution_events VALUES (?, ?, ?, ?, ?, ?)",
        (event_id, execution_id, sequence, event_type, ts, json.dumps(payload, default=str)),
    )
    conn.commit()
    conn.close()
    return {"event_id": event_id, "execution_id": execution_id, "sequence": sequence, "event_type": event_type, "timestamp": ts, "payload": payload}
