"""Evidence gathering and the bounded extra-read loop.

The council does not re-implement entity resolution or capability planning. It
calls the proven investigation engine, which already resolves identifiers,
enforces budgets, and persists evidence with provenance. The council then adds
deliberation on top of that evidence.

A variant may ask for additional reads. Those requests are validated against the
registry and executed through the same registry, under the same budget, and are
recorded as evidence with the same model. Nothing is fabricated.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from ..evidence import model as evidence_model
from ..intelligence.llm import LLMClient
from ..orchestration.capabilities import CapabilityError, CapabilityRegistry
from ..persistence import repository


@dataclass
class GatherResult:
    investigation_id: str
    intent: str
    intent_detail: Dict[str, Any]
    objective: str
    status: str
    headline: str
    answer: str
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    findings: List[Dict[str, Any]] = field(default_factory=list)
    recommendations: List[Dict[str, Any]] = field(default_factory=list)
    proposed_actions: List[Dict[str, Any]] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)
    tool_calls: int = 0
    confidence: float = 0.0


async def gather(query: str, actor: str, engine: Any) -> GatherResult:
    """Run the proven investigation engine and normalise its result."""
    result = await engine.run(query, actor, emit=None)
    intent_detail = result.get("intent_detail") or {}
    return GatherResult(
        investigation_id=result.get("investigation_id", ""),
        intent=result.get("intent", "unknown"),
        intent_detail=intent_detail,
        objective=intent_detail.get("objective", ""),
        status=result.get("status", "COMPLETED"),
        headline=result.get("headline", ""),
        answer=result.get("answer", ""),
        evidence=list(result.get("evidence") or []),
        findings=list(result.get("findings") or []),
        recommendations=list(result.get("recommendations") or []),
        proposed_actions=list(result.get("proposed_actions") or []),
        limitations=list(result.get("limitations") or []),
        tool_calls=int(result.get("tool_calls") or 0),
        confidence=float(result.get("confidence") or 0.0),
    )


class ExtraRead(BaseModel):
    capability: str = Field(description="A capability id from the supplied list.")
    arguments: Dict[str, Any] = Field(default_factory=dict)
    why: str = ""


class ExtraReadPlan(BaseModel):
    reads: List[ExtraRead] = Field(default_factory=list)


def plan_extra_reads(
    *,
    query: str,
    intent: str,
    evidence: Sequence[Dict[str, Any]],
    registry_ids: Sequence[str],
    llm: Optional[LLMClient],
    run_id: Optional[str] = None,
    usage_sink: Optional[Dict[str, Any]] = None,
    limit: int = 3,
) -> List[ExtraRead]:
    """Ask for at most ``limit`` additional reads. Unknown capabilities are dropped."""
    if llm is None or not llm.enabled or not registry_ids:
        return []
    usage: Dict[str, Any] = {}
    plan = llm.complete_json(
        system=(
            "You plan additional read-only data fetches for an operations investigation. "
            "Return only JSON. Choose capabilities only from the supplied list. If the "
            "existing evidence already answers the question, return an empty list. "
            "Never invent a capability id or a record id."
        ),
        user=json.dumps(
            {
                "query": query,
                "intent": intent,
                "capabilities": list(registry_ids),
                "evidence_already_retrieved": [
                    {
                        "tool": row.get("tool"),
                        "record_type": row.get("record_type"),
                        "record_id": row.get("record_id"),
                    }
                    for row in evidence[:12]
                ],
            },
            default=str,
        ),
        schema=ExtraReadPlan,
        purpose="council.plan_extra_reads",
        investigation_id=run_id,
        usage_out=usage,
    )
    if usage_sink is not None:
        usage_sink["calls"] = usage_sink.get("calls", 0) + 1
        usage_sink["prompt_tokens"] = usage_sink.get("prompt_tokens", 0) + usage.get("prompt_tokens", 0)
        usage_sink["completion_tokens"] = usage_sink.get("completion_tokens", 0) + usage.get("completion_tokens", 0)
        usage_sink["total_tokens"] = usage_sink.get("total_tokens", 0) + usage.get("total_tokens", 0)

    if plan is None:
        return []
    allowed = set(registry_ids)
    accepted: List[ExtraRead] = []
    seen: set = set()
    for read in plan.reads:
        key = (read.capability, json.dumps(read.arguments, sort_keys=True, default=str))
        if read.capability not in allowed or key in seen:
            continue
        seen.add(key)
        accepted.append(read)
        if len(accepted) >= limit:
            break
    return accepted


async def execute_extra_reads(
    reads: Sequence[ExtraRead],
    *,
    registry: CapabilityRegistry,
    investigation_id: str,
    budget: int,
    already_used: int,
) -> List[Dict[str, Any]]:
    """Run the extra reads, recording evidence exactly like the main engine."""
    produced: List[Dict[str, Any]] = []
    used = already_used
    for read in reads:
        if used >= budget:
            break
        used += 1
        started = time.perf_counter()
        try:
            result = await registry.invoke(read.capability, read.arguments)
        except (CapabilityError, Exception) as exc:  # noqa: BLE001 - recorded, not raised
            record = evidence_model.build_evidence(
                investigation_id=investigation_id,
                integration_id=read.capability.split(".")[0],
                source_system=read.capability.split(".")[0],
                record_type="unavailable",
                source_record_id=json.dumps(read.arguments, default=str)[:200],
                tool=read.capability,
                observed={"error": str(exc)},
                provenance="direct_adapter",
                retrieval_status=evidence_model.UNAVAILABLE,
                fact_classification=evidence_model.SOURCE_FACT,
            )
            evidence_model.persist_evidence(record)
            produced.append(record.to_dict())
            continue

        latency = round((time.perf_counter() - started) * 1000, 1)
        record = evidence_model.build_evidence(
            investigation_id=investigation_id,
            integration_id=read.capability.split(".")[0],
            source_system=read.capability.split(".")[0],
            record_type=result.record_type,
            source_record_id=result.record_id,
            tool=read.capability,
            observed={
                "record_type": result.record_type,
                "fact_classification": evidence_model.SOURCE_FACT,
                "observed": result.data,
            },
            source_updated_at=result.source_updated_at,
            provenance=result.provenance,
        )
        evidence_model.persist_evidence(record)
        repository.record_investigation_step(
            investigation_id=investigation_id,
            sequence=10_000 + used,
            capability=read.capability,
            arguments=read.arguments,
            status="SUCCEEDED",
            latency_ms=latency,
            evidence_id=record.evidence_id,
            error=None,
        )
        produced.append(record.to_dict())
    return produced
