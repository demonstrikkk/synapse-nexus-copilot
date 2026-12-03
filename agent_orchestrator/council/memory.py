"""Durable council state: runs, episodic memory, A2A transcript, forged tools.

Additive only. These tables live in the same SQLite control database as the
existing schema but are created with ``IF NOT EXISTS`` in their own initialiser,
so the current investigation path is untouched.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..control_db import get_conn

_SCHEMA = """
CREATE TABLE IF NOT EXISTS council_runs (
    run_id        TEXT PRIMARY KEY,
    query         TEXT NOT NULL,
    actor         TEXT,
    variant       TEXT NOT NULL,
    intent        TEXT,
    status        TEXT,
    decision      TEXT,
    agreement     REAL,
    confidence    REAL,
    tool_calls    INTEGER DEFAULT 0,
    llm_calls     INTEGER DEFAULT 0,
    total_tokens  INTEGER DEFAULT 0,
    elapsed_ms    REAL DEFAULT 0,
    result_json   TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS council_memory (
    memory_id     TEXT PRIMARY KEY,
    run_id        TEXT,
    kind          TEXT NOT NULL,
    query         TEXT,
    headline      TEXT,
    text          TEXT,
    vector_json   TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS council_messages (
    message_id    TEXT PRIMARY KEY,
    run_id        TEXT NOT NULL,
    sender        TEXT NOT NULL,
    recipient     TEXT NOT NULL,
    performative  TEXT NOT NULL,
    in_reply_to   TEXT,
    round         INTEGER DEFAULT 0,
    content_json  TEXT,
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forged_tools (
    tool_id         TEXT PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    system          TEXT NOT NULL,
    status          TEXT NOT NULL,
    spec_json       TEXT NOT NULL,
    validation_json TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_council_runs_created ON council_runs(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_council_memory_run ON council_memory(run_id);
CREATE INDEX IF NOT EXISTS idx_council_messages_run ON council_messages(run_id, round);
"""

_ensured: set = set()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


def ensure_schema() -> None:
    from ..control_db import get_control_db_path

    key = str(get_control_db_path())
    if key in _ensured:
        return
    conn = get_conn()
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        conn.close()
    _ensured.add(key)


# ── runs ────────────────────────────────────────────────────────────────────
def save_run(result: Dict[str, Any]) -> str:
    ensure_schema()
    run_id = str(result.get("run_id") or _uid("RUN"))
    consensus = result.get("consensus") or {}
    usage = result.get("usage") or {}
    conn = get_conn()
    try:
        conn.execute(
            """
            INSERT INTO council_runs (
                run_id, query, actor, variant, intent, status, decision, agreement,
                confidence, tool_calls, llm_calls, total_tokens, elapsed_ms,
                result_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status=excluded.status, decision=excluded.decision,
                agreement=excluded.agreement, confidence=excluded.confidence,
                tool_calls=excluded.tool_calls, llm_calls=excluded.llm_calls,
                total_tokens=excluded.total_tokens, elapsed_ms=excluded.elapsed_ms,
                result_json=excluded.result_json
            """,
            (
                run_id,
                result.get("query", ""),
                result.get("actor", ""),
                result.get("variant", ""),
                result.get("intent", ""),
                result.get("status", ""),
                consensus.get("decision", ""),
                float(consensus.get("agreement") or 0.0),
                float(consensus.get("confidence") or 0.0),
                int(result.get("tool_calls") or 0),
                int(usage.get("calls") or 0),
                int(usage.get("total_tokens") or 0),
                float(result.get("elapsed_ms") or 0.0),
                json.dumps(result, default=str),
                result.get("created_at") or _now(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return run_id


def get_run(run_id: str) -> Optional[Dict[str, Any]]:
    ensure_schema()
    conn = get_conn()
    try:
        row = conn.execute("SELECT result_json FROM council_runs WHERE run_id = ?", (run_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    try:
        return json.loads(row["result_json"])
    except (TypeError, ValueError):
        return None


def list_runs(limit: int = 25) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = get_conn()
    try:
        rows = conn.execute(
            """
            SELECT run_id, query, variant, intent, status, decision, agreement,
                   confidence, tool_calls, llm_calls, total_tokens, elapsed_ms, created_at
            FROM council_runs ORDER BY created_at DESC LIMIT ?
            """,
            (max(1, min(limit, 200)),),
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


# ── memory + retrieval ──────────────────────────────────────────────────────
def add_memory(
    *,
    run_id: str,
    kind: str,
    query: str,
    headline: str,
    text: str,
    vector: Optional[Sequence[float]] = None,
) -> str:
    ensure_schema()
    memory_id = _uid("MEM")
    conn = get_conn()
    try:
        conn.execute(
            "INSERT INTO council_memory (memory_id, run_id, kind, query, headline, text, vector_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                memory_id,
                run_id,
                kind,
                query,
                headline,
                text,
                json.dumps(list(vector)) if vector else None,
                _now(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return memory_id


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> set:
    return set(_WORD.findall(text.lower()))


def search_memory(
    query: str,
    *,
    query_vector: Optional[Sequence[float]] = None,
    limit: int = 5,
    min_score: float = 0.2,
) -> List[Dict[str, Any]]:
    """Retrieve similar past runs. Vector cosine when available, lexical otherwise."""
    ensure_schema()
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT memory_id, run_id, kind, query, headline, text, vector_json, created_at "
            "FROM council_memory ORDER BY created_at DESC LIMIT 500"
        ).fetchall()
    finally:
        conn.close()

    query_tokens = _tokens(query)
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for row in rows:
        vector = None
        if row["vector_json"]:
            try:
                vector = json.loads(row["vector_json"])
            except (TypeError, ValueError):
                vector = None
        if query_vector and vector:
            score = _cosine(query_vector, vector)
            method = "cosine"
        else:
            other = _tokens(f"{row['query']} {row['headline']}")
            union = query_tokens | other
            score = len(query_tokens & other) / len(union) if union else 0.0
            method = "lexical"
        if score >= min_score:
            scored.append(
                (
                    score,
                    {
                        "memory_id": row["memory_id"],
                        "run_id": row["run_id"],
                        "kind": row["kind"],
                        "query": row["query"],
                        "headline": row["headline"],
                        "score": round(score, 4),
                        "method": method,
                        "created_at": row["created_at"],
                    },
                )
            )
    scored.sort(key=lambda item: item[0], reverse=True)
    return [entry for _, entry in scored[: max(1, limit)]]


# ── A2A transcript ──────────────────────────────────────────────────────────
def append_message(
    *,
    run_id: str,
    sender: str,
    recipient: str,
    performative: str,
    content: Dict[str, Any],
    in_reply_to: Optional[str] = None,
    round_number: int = 0,
    message_id: Optional[str] = None,
) -> str:
    ensure_schema()
    mid = message_id or _uid("MSG")
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO council_messages "
            "(message_id, run_id, sender, recipient, performative, in_reply_to, round, content_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                mid,
                run_id,
                sender,
                recipient,
                performative,
                in_reply_to,
                int(round_number),
                json.dumps(content, default=str),
                _now(),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return mid


def list_messages(run_id: str) -> List[Dict[str, Any]]:
    ensure_schema()
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT message_id, run_id, sender, recipient, performative, in_reply_to, round, content_json, created_at "
            "FROM council_messages WHERE run_id = ? ORDER BY created_at, round",
            (run_id,),
        ).fetchall()
    finally:
        conn.close()
    out: List[Dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["content"] = json.loads(item.pop("content_json") or "{}")
        except (TypeError, ValueError):
            item["content"] = {}
        out.append(item)
    return out


# ── forged tools ────────────────────────────────────────────────────────────
def upsert_forged_tool(
    spec: Dict[str, Any], *, status: str, validation: Optional[Dict[str, Any]] = None
) -> str:
    ensure_schema()
    name = str(spec["name"])
    now = _now()
    conn = get_conn()
    try:
        row = conn.execute("SELECT tool_id FROM forged_tools WHERE name = ?", (name,)).fetchone()
        if row:
            tool_id = row["tool_id"]
            conn.execute(
                "UPDATE forged_tools SET status = ?, spec_json = ?, validation_json = ?, updated_at = ? "
                "WHERE tool_id = ?",
                (status, json.dumps(spec, default=str), json.dumps(validation or {}, default=str), now, tool_id),
            )
        else:
            tool_id = _uid("TOOL")
            conn.execute(
                "INSERT INTO forged_tools (tool_id, name, system, status, spec_json, validation_json, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    tool_id,
                    name,
                    str(spec.get("system") or ""),
                    status,
                    json.dumps(spec, default=str),
                    json.dumps(validation or {}, default=str),
                    now,
                    now,
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return tool_id


def list_forged_tools() -> List[Dict[str, Any]]:
    ensure_schema()
    conn = get_conn()
    try:
        rows = conn.execute(
            "SELECT tool_id, name, system, status, spec_json, validation_json, created_at, updated_at "
            "FROM forged_tools ORDER BY created_at DESC"
        ).fetchall()
    finally:
        conn.close()
    out: List[Dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        for key in ("spec_json", "validation_json"):
            try:
                item[key.replace("_json", "")] = json.loads(item.pop(key) or "{}")
            except (TypeError, ValueError):
                item[key.replace("_json", "")] = {}
        out.append(item)
    return out


def get_forged_tool(name: str) -> Optional[Dict[str, Any]]:
    for tool in list_forged_tools():
        if tool["name"] == name:
            return tool
    return None
