"""Repository helpers for the v4 tables.

Kept separate from ``control_db`` so schema bootstrapping stays small and the
write paths are easy to audit.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from ..control_db import get_conn, utc_now


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


# ---------------------------------------------------------------- events
def next_investigation_sequence(investigation_id: str) -> int:
    conn = get_conn()
    row = conn.execute(
        "SELECT COALESCE(MAX(sequence), 0) FROM investigation_events WHERE investigation_id = ?",
        (investigation_id,),
    ).fetchone()
    conn.close()
    return int(row[0]) + 1


def record_investigation_event(investigation_id: str, event_type: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    sequence = next_investigation_sequence(investigation_id)
    event_id = f"IEV-{investigation_id}-{sequence:04d}"
    timestamp = utc_now()
    conn = get_conn()
    conn.execute(
        "INSERT INTO investigation_events VALUES (?, ?, ?, ?, ?, ?)",
        (event_id, investigation_id, sequence, event_type, timestamp, json.dumps(payload, default=str)),
    )
    conn.commit()
    conn.close()
    return {
        "event_id": event_id,
        "investigation_id": investigation_id,
        "sequence": sequence,
        "type": event_type,
        "timestamp": timestamp,
        "payload": payload,
    }


def list_investigation_events(investigation_id: str, after_sequence: int = 0) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM investigation_events WHERE investigation_id = ? AND sequence > ? ORDER BY sequence ASC",
        (investigation_id, after_sequence),
    ).fetchall()
    conn.close()
    return [
        {
            "event_id": row["event_id"],
            "investigation_id": row["investigation_id"],
            "sequence": row["sequence"],
            "type": row["event_type"],
            "timestamp": row["timestamp"],
            "payload": json.loads(row["payload_json"]),
        }
        for row in rows
    ]


# ---------------------------------------------------------------- synapse builds
def record_synapse_build(
    *,
    integration_id: str,
    cli_version: str,
    mode: str,
    provider: str,
    model: str,
    project_dir: str,
    server_name: str,
    status: str,
    exit_code: Optional[int],
    generated_path: Optional[str],
    stdout: str,
    stderr: str,
    started_at: str,
    finished_at: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    build_id = _uid("BLD")
    conn = get_conn()
    conn.execute(
        "INSERT INTO synapse_builds VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            build_id,
            integration_id,
            cli_version,
            mode,
            provider,
            model,
            project_dir,
            server_name,
            status,
            exit_code,
            generated_path,
            0,
            started_at,
            finished_at,
            stdout[-20000:],
            stderr[-20000:],
            json.dumps(metadata or {}, default=str),
        ),
    )
    conn.commit()
    conn.close()
    return build_id


def record_generated_tools(build_id: str, server_path: str, tools: List[Dict[str, Any]]) -> None:
    conn = get_conn()
    now = utc_now()
    for tool in tools:
        conn.execute(
            "INSERT OR REPLACE INTO generated_tools VALUES (?, ?, ?, ?, ?, ?)",
            (
                build_id,
                tool.get("name", ""),
                tool.get("description", "") or "",
                json.dumps(tool.get("inputSchema") or tool.get("input_schema") or {}, default=str),
                server_path,
                now,
            ),
        )
    conn.execute("UPDATE synapse_builds SET tool_count = ? WHERE build_id = ?", (len(tools), build_id))
    conn.commit()
    conn.close()


def _build_dict(row: Any) -> Dict[str, Any]:
    data = dict(row)
    metadata = json.loads(data.pop("metadata_json") or "{}")
    data["metadata"] = metadata
    # Surface the transport facts the console and verification scripts need
    # without making every caller re-parse metadata.
    data["transport"] = metadata.get("transport")
    data["server_id"] = metadata.get("server_id")
    return data


def get_latest_build(integration_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM synapse_builds WHERE integration_id = ? ORDER BY started_at DESC LIMIT 1",
        (integration_id,),
    ).fetchone()
    conn.close()
    if not row:
        return None
    return _build_dict(row)


def list_builds(limit: int = 25) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM synapse_builds ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [_build_dict(row) for row in rows]


def list_generated_tools(build_id: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_conn()
    if build_id:
        rows = conn.execute("SELECT * FROM generated_tools WHERE build_id = ? ORDER BY tool_name", (build_id,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM generated_tools ORDER BY discovered_at DESC, tool_name").fetchall()
    conn.close()
    return [
        {
            "build_id": row["build_id"],
            "name": row["tool_name"],
            "description": row["description"],
            "inputSchema": json.loads(row["input_schema_json"]),
            "server_path": row["server_path"],
            "discovered_at": row["discovered_at"],
        }
        for row in rows
    ]


# ---------------------------------------------------------------- mappings
def upsert_entity_mapping(
    *,
    nexus_entity: str,
    dolibarr_ref: Optional[str],
    gitea_ref: Optional[str],
    method: str,
    confidence: float,
    verified: bool,
) -> str:
    conn = get_conn()
    existing = conn.execute(
        "SELECT mapping_id FROM entity_mappings WHERE nexus_entity = ? AND COALESCE(dolibarr_ref,'') = ? AND COALESCE(gitea_ref,'') = ?",
        (nexus_entity, dolibarr_ref or "", gitea_ref or ""),
    ).fetchone()
    mapping_id = existing["mapping_id"] if existing else _uid("MAP")
    conn.execute(
        "INSERT OR REPLACE INTO entity_mappings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (mapping_id, nexus_entity, dolibarr_ref, gitea_ref, method, float(confidence), 1 if verified else 0, utc_now()),
    )
    conn.commit()
    conn.close()
    return mapping_id


def list_entity_mappings(nexus_entity: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = get_conn()
    if nexus_entity:
        rows = conn.execute("SELECT * FROM entity_mappings WHERE nexus_entity = ? ORDER BY created_at DESC", (nexus_entity,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM entity_mappings ORDER BY created_at DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- model calls
def record_model_invocation(
    *,
    investigation_id: Optional[str],
    provider: str,
    model: str,
    purpose: str,
    request_hash: str,
    response_hash: Optional[str],
    latency_ms: float,
    status: str,
    error: Optional[str] = None,
) -> str:
    invocation_id = _uid("LLM")
    conn = get_conn()
    conn.execute(
        "INSERT INTO model_invocations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            invocation_id,
            investigation_id,
            provider,
            model,
            purpose,
            request_hash,
            response_hash,
            float(latency_ms),
            status,
            error,
            utc_now(),
        ),
    )
    conn.commit()
    conn.close()
    return invocation_id


def list_model_invocations(limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM model_invocations ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------- steps
def record_investigation_step(
    *,
    investigation_id: str,
    sequence: int,
    capability: str,
    arguments: Dict[str, Any],
    status: str,
    latency_ms: float,
    evidence_id: Optional[str],
    error: Optional[str] = None,
) -> str:
    step_id = _uid("STP")
    conn = get_conn()
    conn.execute(
        "INSERT INTO investigation_steps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            step_id,
            investigation_id,
            sequence,
            capability,
            json.dumps(arguments, default=str),
            status,
            float(latency_ms),
            evidence_id,
            error,
            utc_now(),
        ),
    )
    conn.commit()
    conn.close()
    return step_id


def list_investigation_steps(investigation_id: str) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM investigation_steps WHERE investigation_id = ? ORDER BY sequence ASC",
        (investigation_id,),
    ).fetchall()
    conn.close()
    return [
        {
            **dict(row),
            "arguments": json.loads(row["arguments_json"]),
        }
        for row in rows
    ]


# ---------------------------------------------------------------- receipts
def record_action_receipt(
    *,
    execution_id: str,
    action_type: str,
    target_system: str,
    target_record: str,
    request: Dict[str, Any],
    response: Dict[str, Any],
    verified: bool,
    verification: Dict[str, Any],
) -> str:
    receipt_id = _uid("RCPT")
    conn = get_conn()
    conn.execute(
        "INSERT INTO action_receipts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            receipt_id,
            execution_id,
            action_type,
            target_system,
            target_record,
            json.dumps(request, default=str),
            json.dumps(response, default=str),
            1 if verified else 0,
            json.dumps(verification, default=str),
            utc_now(),
        ),
    )
    conn.commit()
    conn.close()
    return receipt_id


def list_action_receipts(limit: int = 50) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM action_receipts ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    result = []
    for row in rows:
        result.append(
            {
                **dict(row),
                "request": json.loads(row["request_json"]),
                "response": json.loads(row["response_json"]),
                "verification": json.loads(row["verification_json"]),
                "verified": bool(row["verified"]),
            }
        )
    return result


# ---------------------------------------------------------------- health
def upsert_integration_health(integration_id: str, status: str, latency_ms: float, detail: Dict[str, Any]) -> None:
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO integration_health VALUES (?, ?, ?, ?, ?)",
        (integration_id, status, float(latency_ms), utc_now(), json.dumps(detail, default=str)),
    )
    conn.commit()
    conn.close()


def list_integration_health() -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM integration_health ORDER BY integration_id").fetchall()
    conn.close()
    return [
        {
            "integration_id": row["integration_id"],
            "status": row["status"],
            "latency_ms": row["latency_ms"],
            "checked_at": row["checked_at"],
            "detail": json.loads(row["detail_json"]),
        }
        for row in rows
    ]
