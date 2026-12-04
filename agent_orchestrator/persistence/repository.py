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
    data["build_succeeded"] = metadata.get("build_succeeded")
    data["mcp_ready"] = metadata.get("mcp_ready")
    data["tool_error"] = metadata.get("tool_error")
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


# ------------------------------------------------------- capability registry
def _capability_row(row: Any) -> Dict[str, Any]:
    return {
        "registry_version": row["registry_version"],
        "integration_id": row["integration_id"],
        "capability_id": row["capability_id"],
        "tool_name": row["tool_name"],
        "system": row["system"],
        "description": row["description"],
        "input_schema": json.loads(row["input_schema_json"] or "{}"),
        "provenance": row["provenance"],
        "build_id": row["build_id"],
        "enabled": bool(row["enabled"]),
        "review_status": row["review_status"],
        "reviewed_by": row["reviewed_by"],
        "reviewed_at": row["reviewed_at"],
        "adopted_at": row["adopted_at"],
    }


def get_active_registry_version() -> int:
    conn = get_conn()
    row = conn.execute("SELECT MAX(registry_version) AS version FROM capability_registry").fetchone()
    conn.close()
    return int(row["version"] or 0) if row else 0


def list_capability_registry(version: Optional[int] = None) -> List[Dict[str, Any]]:
    conn = get_conn()
    if version is None:
        version = get_active_registry_version()
    if version <= 0:
        conn.close()
        return []
    rows = conn.execute(
        "SELECT * FROM capability_registry WHERE registry_version = ? ORDER BY integration_id, capability_id",
        (version,),
    ).fetchall()
    conn.close()
    return [_capability_row(row) for row in rows]


def list_registry_versions() -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT registry_version, COUNT(*) AS capability_count, "
        "SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS enabled_count, "
        "MAX(adopted_at) AS adopted_at "
        "FROM capability_registry GROUP BY registry_version ORDER BY registry_version DESC"
    ).fetchall()
    conn.close()
    return [
        {
            "registry_version": int(row["registry_version"]),
            "capability_count": int(row["capability_count"]),
            "enabled_count": int(row["enabled_count"] or 0),
            "adopted_at": row["adopted_at"],
        }
        for row in rows
    ]


def adopt_capabilities(
    *,
    integration_id: str,
    build_id: Optional[str],
    tools: List[Dict[str, Any]],
    provenance: str,
    known_capability_ids: Optional[set] = None,
    reviewer: str = "system",
) -> Dict[str, Any]:
    """Create a new registry version that includes the discovered tools.

    Existing capabilities keep their enabled/review state. New tools default to
    disabled and ``PENDING_REVIEW`` unless they are already part of the
    code-reviewed static registry (``known_capability_ids``).
    """
    known = known_capability_ids or set()
    current = list_capability_registry()
    existing = {row["capability_id"]: row for row in current}
    next_version = get_active_registry_version() + 1
    now = utc_now()

    incoming: List[Dict[str, Any]] = []
    added: List[str] = []
    disabled: List[str] = []
    for tool in tools:
        tool_name = str(tool.get("name") or "").strip()
        if not tool_name:
            continue
        capability_id = f"{integration_id}.{tool_name}"
        previous = existing.get(capability_id)
        if previous:
            enabled = previous["enabled"]
            review_status = previous["review_status"]
            reviewed_by = previous["reviewed_by"]
            reviewed_at = previous["reviewed_at"]
        elif capability_id in known:
            enabled = True
            review_status = "REVIEWED"
            reviewed_by = "static-registry"
            reviewed_at = now
        else:
            enabled = False
            review_status = "PENDING_REVIEW"
            reviewed_by = None
            reviewed_at = None
            disabled.append(capability_id)
        if previous is None:
            added.append(capability_id)
        incoming.append(
            {
                "capability_id": capability_id,
                "integration_id": integration_id,
                "tool_name": tool_name,
                "system": integration_id,
                "description": tool.get("description") or "",
                "input_schema": tool.get("inputSchema") or tool.get("input_schema") or {},
                "provenance": provenance,
                "build_id": build_id,
                "enabled": enabled,
                "review_status": review_status,
                "reviewed_by": reviewed_by,
                "reviewed_at": reviewed_at,
            }
        )

    # Carry forward the other integration's capabilities. Tools this integration
    # no longer exposes are removed from the new version: a stale tool must not
    # stay invokable after the server contract changed.
    incoming_ids = {row["capability_id"] for row in incoming}
    carried = [
        row
        for row in current
        if row["integration_id"] != integration_id
    ]
    removed = sorted(
        row["capability_id"]
        for row in current
        if row["integration_id"] == integration_id
        and row["capability_id"] not in incoming_ids
    )

    conn = get_conn()
    try:
        for row in carried + incoming:
            conn.execute(
                "INSERT INTO capability_registry "
                "(registry_version, integration_id, capability_id, tool_name, system, description, "
                "input_schema_json, provenance, build_id, enabled, review_status, reviewed_by, "
                "reviewed_at, adopted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    next_version,
                    row["integration_id"],
                    row["capability_id"],
                    row["tool_name"],
                    row["system"],
                    row["description"],
                    json.dumps(row["input_schema"], default=str),
                    row["provenance"],
                    row["build_id"],
                    1 if row["enabled"] else 0,
                    row["review_status"],
                    row["reviewed_by"],
                    row["reviewed_at"],
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()

    return {
        "registry_version": next_version,
        "added": added,
        "disabled": disabled,
        "removed": removed,
        "carried": len(carried),
        "integration_id": integration_id,
        "provenance": provenance,
    }


def set_capability_review(
    capability_id: str,
    *,
    enabled: bool,
    reviewer: str,
    version: Optional[int] = None,
) -> Dict[str, Any]:
    conn = get_conn()
    current_version = version or get_active_registry_version()
    row = conn.execute(
        "SELECT * FROM capability_registry WHERE registry_version = ? AND capability_id = ?",
        (current_version, capability_id),
    ).fetchone()
    if not row:
        conn.close()
        raise KeyError(f"Capability '{capability_id}' is not in registry version {current_version}.")
    conn.execute(
        "UPDATE capability_registry SET enabled = ?, review_status = ?, reviewed_by = ?, reviewed_at = ? "
        "WHERE registry_version = ? AND capability_id = ?",
        (
            1 if enabled else 0,
            "REVIEWED" if enabled else "DISABLED",
            reviewer,
            utc_now(),
            current_version,
            capability_id,
        ),
    )
    conn.commit()
    updated = conn.execute(
        "SELECT * FROM capability_registry WHERE registry_version = ? AND capability_id = ?",
        (current_version, capability_id),
    ).fetchone()
    conn.close()
    return _capability_row(updated)


def mark_build_mcp_error(build_id: str, error: str) -> None:
    conn = get_conn()
    row = conn.execute("SELECT metadata_json FROM synapse_builds WHERE build_id = ?", (build_id,)).fetchone()
    if not row:
        conn.close()
        return
    metadata = json.loads(row["metadata_json"] or "{}")
    metadata["mcp_ready"] = False
    metadata["tool_error"] = str(error)
    conn.execute(
        "UPDATE synapse_builds SET status = ?, metadata_json = ?, stderr = ? WHERE build_id = ?",
        ("MCP_NOT_READY", json.dumps(metadata, default=str), str(error)[-20000:], build_id),
    )
    conn.commit()
    conn.close()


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


# ------------------------------------------------------------- relationships
_RELATIONSHIP_STATUSES = {"VERIFIED", "PENDING", "REJECTED"}


def upsert_relationship(
    *,
    source_system: str,
    source_object_type: str,
    source_record_id: str,
    target_system: str,
    target_object_type: str,
    target_record_id: str,
    relationship_type: str,
    match_method: str,
    verification_status: str,
    evidence: str = "",
    investigation_id: Optional[str] = None,
) -> str:
    """Insert or update one explicit edge in the operational relationship graph.

    A previously VERIFIED edge is never downgraded by a later candidate
    observation: verification is a deliberate act, not a side effect of the
    last investigation that happened to mention the records.
    """
    status = str(verification_status or "PENDING").upper()
    if status not in _RELATIONSHIP_STATUSES:
        raise ValueError(f"Unsupported relationship verification status: {verification_status}")
    now = utc_now()
    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT relationship_id, verification_status FROM relationships "
            "WHERE source_system = ? AND source_object_type = ? AND source_record_id = ? "
            "AND target_system = ? AND target_object_type = ? AND target_record_id = ? "
            "AND relationship_type = ?",
            (
                source_system,
                source_object_type,
                str(source_record_id),
                target_system,
                target_object_type,
                str(target_record_id),
                relationship_type,
            ),
        ).fetchone()
        final_status = status
        if existing and existing["verification_status"] == "VERIFIED" and status != "VERIFIED":
            final_status = "VERIFIED"
        last_verified_at = now if final_status == "VERIFIED" else None
        if existing:
            relationship_id = existing["relationship_id"]
            conn.execute(
                "UPDATE relationships SET match_method = ?, verification_status = ?, "
                "evidence = ?, investigation_id = COALESCE(?, investigation_id), "
                "last_verified_at = COALESCE(?, last_verified_at), updated_at = ? "
                "WHERE relationship_id = ?",
                (
                    match_method,
                    final_status,
                    evidence,
                    investigation_id,
                    last_verified_at,
                    now,
                    relationship_id,
                ),
            )
        else:
            relationship_id = _uid("REL")
            conn.execute(
                "INSERT INTO relationships VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    relationship_id,
                    source_system,
                    source_object_type,
                    str(source_record_id),
                    target_system,
                    target_object_type,
                    str(target_record_id),
                    relationship_type,
                    match_method,
                    final_status,
                    evidence,
                    investigation_id,
                    last_verified_at,
                    now,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return relationship_id


def list_relationships(
    *,
    investigation_id: Optional[str] = None,
    verification_status: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if investigation_id:
        clauses.append("investigation_id = ?")
        params.append(investigation_id)
    if verification_status:
        clauses.append("verification_status = ?")
        params.append(str(verification_status).upper())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(int(limit), 1000)))
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM relationships {where} ORDER BY created_at DESC, relationship_id LIMIT ?",
            params,
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def relationship_summary() -> Dict[str, Any]:
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT verification_status, COUNT(*) AS count FROM relationships GROUP BY verification_status"
        ).fetchall()
    finally:
        conn.close()
    counts = {row["verification_status"]: row["count"] for row in rows}
    return {
        "total": sum(counts.values()),
        "verified": counts.get("VERIFIED", 0),
        "pending": counts.get("PENDING", 0),
        "rejected": counts.get("REJECTED", 0),
    }


# ------------------------------------------------------------- source changes
def _dedup_key(
    source_system: str,
    source_object_type: str,
    source_record_id: str,
    change_type: str,
    occurred_at: str,
    delivery_id: Optional[str],
    payload: Dict[str, Any],
) -> str:
    import hashlib

    if delivery_id:
        material = f"{source_system}|{source_object_type}|{source_record_id}|{delivery_id}"
    else:
        material = "|".join(
            [
                source_system,
                source_object_type,
                str(source_record_id),
                change_type,
                occurred_at,
                json.dumps(payload, sort_keys=True, default=str),
            ]
        )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def record_source_change(
    *,
    source_system: str,
    source_object_type: str,
    source_record_id: str,
    change_type: str,
    occurred_at: str,
    payload: Optional[Dict[str, Any]] = None,
    delivery_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Persist one change event exactly once, with a per-record order.

    The unique ``dedup_key`` is the idempotency boundary. A retried delivery
    returns the original event and never increments the sequence.
    """
    payload = payload or {}
    system = str(source_system).lower()
    object_type = str(source_object_type).lower()
    record_id = str(source_record_id)
    dedup = _dedup_key(
        system, object_type, record_id, change_type, occurred_at, delivery_id, payload
    )
    event_id = f"SCE-{dedup[:16].upper()}"
    now = utc_now()

    conn = get_conn()
    try:
        existing = conn.execute(
            "SELECT * FROM source_change_events WHERE dedup_key = ?", (dedup,)
        ).fetchone()
        if existing:
            result = _event_row(existing)
            result["duplicate"] = True
            return result

        row = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) AS seq, MAX(occurred_at) AS latest "
            "FROM source_change_events WHERE source_system = ? AND source_object_type = ? "
            "AND source_record_id = ?",
            (system, object_type, record_id),
        ).fetchone()
        sequence = int(row["seq"]) + 1
        latest = row["latest"]
        status = "OUT_OF_ORDER" if latest and occurred_at < latest else "ACCEPTED"
        conn.execute(
            "INSERT INTO source_change_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                event_id,
                dedup,
                system,
                object_type,
                record_id,
                change_type,
                occurred_at,
                now,
                sequence,
                delivery_id,
                status,
                json.dumps(payload, default=str),
                "{}",
                None,
            ),
        )
        conn.commit()
        stored = conn.execute(
            "SELECT * FROM source_change_events WHERE event_id = ?", (event_id,)
        ).fetchone()
        result = _event_row(stored)
        result["duplicate"] = False
        return result
    finally:
        conn.close()


def _event_row(row: Any) -> Dict[str, Any]:
    item = dict(row)
    item["payload"] = json.loads(item.get("payload") or "{}")
    item["impact"] = json.loads(item.get("impact") or "{}")
    return item


def get_source_change(event_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    try:
        row = conn.execute(
            "SELECT * FROM source_change_events WHERE event_id = ?", (event_id,)
        ).fetchone()
    finally:
        conn.close()
    return _event_row(row) if row else None


def list_source_changes(
    *, limit: int = 100, source_system: Optional[str] = None
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if source_system:
        clauses.append("source_system = ?")
        params.append(str(source_system).lower())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(max(1, min(int(limit), 500)))
    conn = get_conn()
    try:
        rows = conn.execute(
            f"SELECT * FROM source_change_events {where} ORDER BY received_at DESC LIMIT ?",
            params,
        ).fetchall()
    finally:
        conn.close()
    return [_event_row(row) for row in rows]


def source_change_impact(event: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic graph neighbourhood of a changed record.

    We do not guess. The impact is exactly the set of verified or pending
    relationship edges that touch the changed record, plus the investigations
    that recorded those edges.
    """
    system = event["source_system"]
    record_id = str(event["source_record_id"])
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT * FROM relationships WHERE "
            "(source_system = ? AND source_record_id = ?) OR "
            "(target_system = ? AND target_record_id = ?) "
            "ORDER BY created_at DESC",
            (system, record_id, system, record_id),
        ).fetchall()
    finally:
        conn.close()

    edges = [dict(row) for row in rows]
    nodes = set()
    investigations = set()
    for edge in edges:
        nodes.add(
            (
                edge["source_system"],
                edge["source_object_type"],
                str(edge["source_record_id"]),
            )
        )
        nodes.add(
            (
                edge["target_system"],
                edge["target_object_type"],
                str(edge["target_record_id"]),
            )
        )
        if edge.get("investigation_id"):
            investigations.add(edge["investigation_id"])

    return {
        "changed": {
            "system": system,
            "object_type": event["source_object_type"],
            "record_id": record_id,
        },
        "affected_nodes": [
            {"system": s, "object_type": o, "record_id": r}
            for s, o, r in sorted(nodes)
        ],
        "edges": [
            {
                "relationship_id": edge["relationship_id"],
                "source": f"{edge['source_system']}:{edge['source_record_id']}",
                "target": f"{edge['target_system']}:{edge['target_record_id']}",
                "type": edge["relationship_type"],
                "verification_status": edge["verification_status"],
            }
            for edge in edges
        ],
        "affected_investigations": sorted(investigations),
        "verified_edges": sum(1 for edge in edges if edge["verification_status"] == "VERIFIED"),
        "pending_edges": sum(1 for edge in edges if edge["verification_status"] == "PENDING"),
        "formula": "impact = relationship edges touching the changed record; no inferred links",
    }


def refresh_source_change(event_id: str) -> Optional[Dict[str, Any]]:
    event = get_source_change(event_id)
    if not event:
        return None
    impact = source_change_impact(event)
    conn = get_conn()
    try:
        conn.execute(
            "UPDATE source_change_events SET status = 'REFRESHED', impact = ?, refreshed_at = ? "
            "WHERE event_id = ?",
            (json.dumps(impact, default=str), utc_now(), event_id),
        )
        conn.commit()
    finally:
        conn.close()
    refreshed = get_source_change(event_id)
    if refreshed:
        refreshed["impact"] = impact
    return refreshed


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
