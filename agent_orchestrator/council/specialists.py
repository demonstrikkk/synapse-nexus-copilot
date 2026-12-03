"""Specialist agents and the critique pass.

Four roles with genuinely different mandates. Each returns a schema-validated
opinion; a claim that cites an evidence id the investigation did not retrieve is
downgraded, so no agent can present an invented fact as a source fact.

When no model is configured every role still produces an opinion from the
evidence with a deterministic heuristic, so the council degrades instead of
failing.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Sequence

from pydantic import BaseModel, Field

from ..intelligence.llm import LLMClient
from .types import (
    AgentCard,
    Claim,
    Critique,
    Polarity,
    SpecialistOpinion,
    Stance,
    ToolRequest,
)

MAX_DIGEST_CHARS = 6000
MAX_EVIDENCE_ROWS = 24


AGENT_CARDS: Dict[str, AgentCard] = {
    "fulfilment": AgentCard(
        name="fulfilment",
        role="Fulfilment analyst",
        description=(
            "Reads sales orders, order lines, products, stock and supplier records. "
            "Owns questions about delivery timing, availability and replenishment."
        ),
        skills=["order_status", "stock_position", "supplier_lead_time", "replenishment"],
    ),
    "support": AgentCard(
        name="support",
        role="Support analyst",
        description=(
            "Reads issues, comments and labels. Owns questions about customer impact, "
            "open escalations and what has already been communicated."
        ),
        skills=["issue_triage", "customer_impact", "escalation_history"],
    ),
    "finance": AgentCard(
        name="finance",
        role="Finance controller",
        description=(
            "Owns quantities, unit cost, spend authority and supplier terms. Challenges "
            "any proposal whose numbers or authority are not grounded in a record."
        ),
        skills=["cost_exposure", "quantity_check", "spend_authority"],
    ),
    "risk": AgentCard(
        name="risk",
        role="Risk and policy officer",
        description=(
            "Adversarial reviewer. Asks what would make the conclusion wrong, which "
            "evidence is missing, and whether a proposed action is safe and reversible."
        ),
        skills=["evidence_gap_analysis", "failure_modes", "policy_check", "red_team"],
    ),
}


class OpinionPayload(BaseModel):
    """What a specialist model returns. Identity is assigned by the harness."""

    stance: Stance = Stance.CAUTION
    summary: str = ""
    claims: List[Claim] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    tool_requests: List[ToolRequest] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class CritiquePayload(BaseModel):
    target_specialist: str
    verdict: str = "PARTIAL"
    objections: List[str] = Field(default_factory=list)
    requested_evidence: List[str] = Field(default_factory=list)
    challenged_claim_keys: List[str] = Field(default_factory=list)


class CritiqueBatch(BaseModel):
    critiques: List[CritiquePayload] = Field(default_factory=list)


def digest_evidence(evidence: Sequence[Dict[str, Any]]) -> str:
    """A compact, bounded view of the evidence for a model prompt."""
    lines: List[str] = []
    for row in evidence[:MAX_EVIDENCE_ROWS]:
        data = row.get("observed")
        if data is None:
            data = row.get("data")
        try:
            rendered = json.dumps(data, default=str)[:400]
        except (TypeError, ValueError):
            rendered = str(data)[:400]
        lines.append(
            f"- {row.get('evidence_id') or row.get('id')} | {row.get('source_system')} "
            f"| {row.get('tool')} | {row.get('record_type')}:{row.get('record_id')} "
            f"| freshness={row.get('freshness')} | {rendered}"
        )
    return "\n".join(lines) or "(no evidence retrieved)"


def build_context(
    *,
    query: str,
    intent: str,
    objective: str,
    evidence: Sequence[Dict[str, Any]],
    memory_hits: Sequence[Dict[str, Any]] = (),
    registry_ids: Sequence[str] = (),
) -> Dict[str, Any]:
    return {
        "query": query,
        "intent": intent,
        "objective": objective,
        "evidence_digest": digest_evidence(evidence),
        "evidence_ids": [row.get("evidence_id") or row.get("id") for row in evidence],
        "memory": [
            {"query": hit.get("query"), "headline": hit.get("headline"), "score": hit.get("score")}
            for hit in memory_hits[:5]
        ],
        "available_capabilities": list(registry_ids),
    }


_MANDATE = {
    "fulfilment": (
        "You are the FULFILMENT analyst. Reason only about orders, order lines, products, "
        "stock levels, reorder thresholds and supplier availability. State what is true now, "
        "what it implies for delivery, and what you cannot tell from the evidence."
    ),
    "support": (
        "You are the SUPPORT analyst. Reason only about issues, comments, labels, what the "
        "customer has been told, and how long an issue has been open. Distinguish an open "
        "issue from a resolved one, and do not assume a comment means resolution."
    ),
    "finance": (
        "You are the FINANCE controller. Reason only about quantities, unit cost, total "
        "exposure, supplier terms and who is authorised to spend. Recompute any quantity or "
        "amount from the evidence; never accept a number the evidence does not support."
    ),
    "risk": (
        "You are the RISK and POLICY officer, and your job is to attack the emerging "
        "conclusion. Name the assumption that would make it wrong, the evidence that is "
        "missing, and whether any proposed action is irreversible, out of policy, or beyond "
        "the approver's authority. Prefer BLOCK or CAUTION when evidence is thin."
    ),
}


def _system_prompt(role: str) -> str:
    return (
        f"{_MANDATE.get(role, _MANDATE['fulfilment'])}\n\n"
        "Return only JSON matching the schema. Rules:\n"
        "- every claim must cite evidence ids from the supplied digest; if you cannot cite "
        "one, set category to HYPOTHESIS and put it in missing_evidence instead;\n"
        "- use SOURCE_FACT only for a value read directly from a record;\n"
        "- use DERIVED only for arithmetic you can show from those values;\n"
        "- never invent a customer, order, issue, product, quantity or price;\n"
        "- set tool_requests only when a capability you need is absent from the list;\n"
        "- confidence is your own 0..1 belief in your stance, not a probability of being right."
    )


def _user_prompt(role: str, context: Dict[str, Any]) -> str:
    return json.dumps(
        {
            "role": role,
            "query": context["query"],
            "intent": context["intent"],
            "objective": context["objective"],
            "evidence": context["evidence_digest"],
            "prior_cases": context.get("memory", []),
            "available_capabilities": context.get("available_capabilities", []),
        },
        default=str,
    )


def sanitize_opinion(
    opinion: SpecialistOpinion, valid_ids: Iterable[str]
) -> SpecialistOpinion:
    """Drop invented evidence ids and downgrade unsupported claims."""
    allowed = {str(value) for value in valid_ids if value}
    claims: List[Claim] = []
    for claim in opinion.claims:
        cited = [cid for cid in claim.evidence_ids if cid in allowed]
        category = claim.category
        if not cited and category in {"SOURCE_FACT", "DERIVED", "VERIFIED_OUTCOME"}:
            category = "HYPOTHESIS"
        claims.append(
            claim.model_copy(update={"evidence_ids": cited, "category": category})
        )
    missing = list(dict.fromkeys(opinion.missing_evidence))
    missing += [
        f"unsupported claim downgraded: {c.text[:120]}"
        for c in claims
        if c.category == "HYPOTHESIS" and not c.evidence_ids
    ]
    return opinion.model_copy(update={"claims": claims, "missing_evidence": missing[:12]})


def deterministic_opinion(role: str, context: Dict[str, Any]) -> SpecialistOpinion:
    """Evidence-grounded opinion used when no model is available."""
    evidence_ids = [str(value) for value in context.get("evidence_ids", []) if value]
    claims: List[Claim] = []
    missing: List[str] = []

    if role == "risk":
        if len(evidence_ids) < 2:
            missing.append("fewer than two independent evidence records")
            stance = Stance.INSUFFICIENT
        else:
            stance = Stance.CAUTION
        claims.append(
            Claim(
                key="risk:evidence_depth",
                text=f"{len(evidence_ids)} evidence records were retrieved for this question.",
                category="DERIVED",
                evidence_ids=evidence_ids[:4],
                polarity=Polarity.NEUTRAL,
            )
        )
        return SpecialistOpinion(
            specialist=role,
            stance=stance,
            summary="Deterministic risk pass: evidence depth only.",
            claims=claims,
            missing_evidence=missing,
            confidence=0.4 if evidence_ids else 0.0,
        )

    if not evidence_ids:
        return SpecialistOpinion(
            specialist=role,
            stance=Stance.INSUFFICIENT,
            summary="No evidence was retrieved for this specialist's domain.",
            missing_evidence=[f"{role}: no records retrieved"],
            confidence=0.0,
        )

    claims.append(
        Claim(
            key=f"{role}:evidence",
            text=f"{len(evidence_ids)} records were retrieved and are current.",
            category="DERIVED",
            evidence_ids=evidence_ids[:4],
            polarity=Polarity.SUPPORT,
        )
    )
    return SpecialistOpinion(
        specialist=role,
        stance=Stance.CAUTION,
        summary=f"Deterministic {role} pass over {len(evidence_ids)} records.",
        claims=claims,
        missing_evidence=missing,
        confidence=min(0.6, 0.2 + 0.05 * len(evidence_ids)),
    )


def form_opinion(
    role: str,
    context: Dict[str, Any],
    *,
    llm: Optional[LLMClient] = None,
    usage_sink: Optional[Dict[str, Any]] = None,
    run_id: Optional[str] = None,
) -> SpecialistOpinion:
    if llm is None or not llm.enabled:
        return deterministic_opinion(role, context)

    usage: Dict[str, Any] = {}
    payload = llm.complete_json(
        system=_system_prompt(role),
        user=_user_prompt(role, context),
        schema=OpinionPayload,
        purpose=f"council.opinion.{role}",
        investigation_id=run_id,
        usage_out=usage,
    )
    if usage_sink is not None:
        usage_sink.setdefault("calls", 0)
        usage_sink["calls"] += 1
        usage_sink["prompt_tokens"] = usage_sink.get("prompt_tokens", 0) + usage.get("prompt_tokens", 0)
        usage_sink["completion_tokens"] = usage_sink.get("completion_tokens", 0) + usage.get("completion_tokens", 0)
        usage_sink["total_tokens"] = usage_sink.get("total_tokens", 0) + usage.get("total_tokens", 0)

    if payload is None:
        return deterministic_opinion(role, context)

    opinion = SpecialistOpinion(
        specialist=role,
        stance=payload.stance,
        summary=payload.summary,
        claims=payload.claims,
        missing_evidence=payload.missing_evidence,
        tool_requests=payload.tool_requests,
        confidence=payload.confidence,
    )
    return sanitize_opinion(opinion, context.get("evidence_ids", []))


def deterministic_critique(own: SpecialistOpinion, other: SpecialistOpinion) -> Critique:
    own_keys = {claim.key: claim for claim in own.claims}
    objections: List[str] = []
    challenged: List[str] = []
    for claim in other.claims:
        mine = own_keys.get(claim.key)
        if mine and mine.polarity != claim.polarity and Polarity.NEUTRAL not in {mine.polarity, claim.polarity}:
            objections.append(
                f"'{claim.key}': you say {claim.polarity.value.lower()}, I say {mine.polarity.value.lower()}."
            )
            challenged.append(claim.key)
    verdict = "DISAGREE" if objections else ("AGREE" if own.stance == other.stance else "PARTIAL")
    return Critique(
        from_specialist=own.specialist,
        target_specialist=other.specialist,
        verdict=verdict,
        objections=objections[:5],
        requested_evidence=list(other.missing_evidence)[:3],
        challenged_claim_keys=challenged,
    )


def critique(
    own: SpecialistOpinion,
    others: Sequence[SpecialistOpinion],
    context: Dict[str, Any],
    *,
    llm: Optional[LLMClient] = None,
    usage_sink: Optional[Dict[str, Any]] = None,
    run_id: Optional[str] = None,
) -> List[Critique]:
    if llm is None or not llm.enabled:
        return [deterministic_critique(own, other) for other in others]

    others_digest = [
        {
            "specialist": other.specialist,
            "stance": other.stance.value,
            "claims": [
                {"key": claim.key, "text": claim.text, "polarity": claim.polarity.value, "evidence": claim.evidence_ids}
                for claim in other.claims
            ],
            "missing_evidence": other.missing_evidence,
        }
        for other in others
    ]
    usage: Dict[str, Any] = {}
    batch = llm.complete_json(
        system=(
            f"{_MANDATE.get(own.specialist, _MANDATE['fulfilment'])}\n\n"
            "You are reviewing the other specialists' opinions. Return only JSON. For each "
            "target, state AGREE, PARTIAL or DISAGREE, give concrete objections grounded in the "
            "evidence digest, and name the claim keys you challenge. Do not invent evidence."
        ),
        user=json.dumps(
            {
                "query": context["query"],
                "evidence": context["evidence_digest"],
                "your_opinion": {
                    "stance": own.stance.value,
                    "claims": [
                        {"key": c.key, "text": c.text, "polarity": c.polarity.value}
                        for c in own.claims
                    ],
                },
                "others": others_digest,
            },
            default=str,
        ),
        schema=CritiqueBatch,
        purpose=f"council.critique.{own.specialist}",
        investigation_id=run_id,
        usage_out=usage,
    )
    if usage_sink is not None:
        usage_sink["calls"] = usage_sink.get("calls", 0) + 1
        usage_sink["prompt_tokens"] = usage_sink.get("prompt_tokens", 0) + usage.get("prompt_tokens", 0)
        usage_sink["completion_tokens"] = usage_sink.get("completion_tokens", 0) + usage.get("completion_tokens", 0)
        usage_sink["total_tokens"] = usage_sink.get("total_tokens", 0) + usage.get("total_tokens", 0)

    if batch is None:
        return [deterministic_critique(own, other) for other in others]

    valid_targets = {other.specialist for other in others}
    results = [
        Critique(
            from_specialist=own.specialist,
            target_specialist=item.target_specialist,
            verdict=item.verdict if item.verdict in {"AGREE", "PARTIAL", "DISAGREE"} else "PARTIAL",
            objections=item.objections[:5],
            requested_evidence=item.requested_evidence[:3],
            challenged_claim_keys=item.challenged_claim_keys[:6],
        )
        for item in batch.critiques
        if item.target_specialist in valid_targets
    ]
    return results or [deterministic_critique(own, other) for other in others]
