"""Evidence primitives.

Every finding produced by an investigation must point at evidence. Evidence is
immutable, content-hashed, and tagged with an explicit freshness state so the UI
can distinguish *what the source system said* from *what Nexus calculated* from
*what the model interpreted*.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from ..control_db import get_conn, utc_now

# Fact classifications. These are deliberately coarse and explicit.
SOURCE_FACT = "SOURCE_FACT"
DERIVED = "DERIVED"
MODEL_INTERPRETATION = "MODEL_INTERPRETATION"
HYPOTHESIS = "HYPOTHESIS"
RECOMMENDATION = "RECOMMENDATION"
APPROVED_ACTION = "APPROVED_ACTION"
VERIFIED_OUTCOME = "VERIFIED_OUTCOME"

# Freshness states.
CURRENT = "CURRENT"
STALE = "STALE"
UNAVAILABLE = "UNAVAILABLE"
UNKNOWN = "UNKNOWN"
INVALID = "INVALID"

STALE_AFTER_HOURS = 72


def _parse_ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def freshness_for(source_updated_at: Any, *, now: Optional[datetime] = None) -> str:
    parsed = _parse_ts(source_updated_at)
    if parsed is None:
        return UNKNOWN
    current = now or datetime.now(timezone.utc)
    if current - parsed > timedelta(hours=STALE_AFTER_HOURS):
        return STALE
    return CURRENT


def content_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class EvidenceRecord:
    evidence_id: str
    investigation_id: str
    integration_id: str
    source_system: str
    record_type: str
    source_record_id: str
    tool: str
    retrieved_at: str
    source_updated_at: Optional[str]
    content_hash: str
    freshness: str
    retrieval_status: str
    fact_classification: str
    provenance: str
    observed: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "investigation_id": self.investigation_id,
            "integration_id": self.integration_id,
            "source_system": self.source_system,
            "record_type": self.record_type,
            "source_record_id": self.source_record_id,
            "tool": self.tool,
            "retrieved_at": self.retrieved_at,
            "source_updated_at": self.source_updated_at,
            "content_hash": self.content_hash,
            "freshness": self.freshness,
            "retrieval_status": self.retrieval_status,
            "fact_classification": self.fact_classification,
            "provenance": self.provenance,
            "observed": self.observed,
        }


def build_evidence(
    *,
    investigation_id: str,
    integration_id: str,
    source_system: str,
    record_type: str,
    source_record_id: str,
    tool: str,
    observed: Any,
    source_updated_at: Any = None,
    provenance: str = "direct_adapter",
    fact_classification: str = SOURCE_FACT,
    retrieval_status: Optional[str] = None,
) -> EvidenceRecord:
    status = retrieval_status or CURRENT
    return EvidenceRecord(
        evidence_id=f"EV-{uuid.uuid4().hex[:10].upper()}",
        investigation_id=investigation_id,
        integration_id=integration_id,
        source_system=source_system,
        record_type=record_type,
        source_record_id=str(source_record_id),
        tool=tool,
        retrieved_at=utc_now(),
        source_updated_at=str(source_updated_at) if source_updated_at else None,
        content_hash=content_hash(observed),
        freshness=freshness_for(source_updated_at) if status == CURRENT else status,
        retrieval_status=status,
        fact_classification=fact_classification,
        provenance=provenance,
        observed=observed if isinstance(observed, dict) else {"value": observed},
    )


def persist_evidence(record: EvidenceRecord) -> None:
    conn = get_conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO evidence_records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.evidence_id,
                record.investigation_id,
                record.source_system,
                record.tool,
                record.source_record_id,
                record.retrieved_at,
                record.source_updated_at,
                record.freshness,
                record.retrieval_status,
                record.provenance,
                "v4",
                record.content_hash,
                json.dumps(record.to_dict(), default=str),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def load_evidence(investigation_id: str) -> List[Dict[str, Any]]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM evidence_records WHERE investigation_id = ? ORDER BY retrieved_at ASC",
        (investigation_id,),
    ).fetchall()
    conn.close()
    result = []
    for row in rows:
        observed = json.loads(row["observed_json"])
        result.append(
            {
                "evidence_id": row["evidence_id"],
                "investigation_id": row["investigation_id"],
                "source_system": row["source_system"],
                "record_type": observed.get("record_type", ""),
                "source_record_id": row["source_record_id"],
                "tool": row["source_endpoint"],
                "retrieved_at": row["retrieved_at"],
                "source_updated_at": row["source_updated_at"],
                "freshness": row["freshness"],
                "retrieval_status": row["retrieval_status"],
                "fact_classification": observed.get("fact_classification", SOURCE_FACT),
                "provenance": row["provenance"],
                "content_hash": row["content_hash"],
                "observed": observed.get("observed", {}),
            }
        )
    return result
