"""Deterministic consensus over specialist opinions.

No model decides the agreement score, the decision, or the confidence. Those are
computed from the validated claims, the critique verdicts, and the evidence count,
so the same inputs always produce the same verdict and the number is explainable.
"""
from __future__ import annotations

from itertools import combinations
from typing import Dict, Iterable, List, Sequence, Tuple

from .types import (
    Claim,
    Conflict,
    Consensus,
    Critique,
    Polarity,
    SpecialistOpinion,
    Stance,
)

AGREEMENT_THRESHOLD = 0.55


def _stance_score(a: Stance, b: Stance) -> float:
    if a == b:
        return 1.0
    if {a, b} <= {Stance.PROCEED, Stance.CAUTION}:
        return 0.5
    if Stance.INSUFFICIENT in {a, b}:
        return 0.25
    return 0.0


def _claim_overlap(a: SpecialistOpinion, b: SpecialistOpinion) -> float:
    keys_a = {claim.key for claim in a.claims}
    keys_b = {claim.key for claim in b.claims}
    if not keys_a or not keys_b:
        return 0.0
    return len(keys_a & keys_b) / len(keys_a | keys_b)


def find_conflicts(opinions: Sequence[SpecialistOpinion]) -> List[Conflict]:
    by_key: Dict[str, List[Tuple[str, Claim]]] = {}
    for opinion in opinions:
        for claim in opinion.claims:
            by_key.setdefault(claim.key, []).append((opinion.specialist, claim))

    conflicts: List[Conflict] = []
    for key, entries in sorted(by_key.items()):
        supporters = sorted({name for name, claim in entries if claim.polarity == Polarity.SUPPORT})
        refuters = sorted({name for name, claim in entries if claim.polarity == Polarity.REFUTE})
        if supporters and refuters:
            conflicts.append(
                Conflict(
                    key=key,
                    supporters=supporters,
                    refuters=refuters,
                    claims=[claim.text[:200] for _, claim in entries][:6],
                )
            )
    return conflicts


def compute_consensus(
    opinions: Sequence[SpecialistOpinion],
    critiques: Sequence[Critique],
    *,
    evidence_count: int,
    verified_correlations: int = 0,
    rounds: int = 0,
    threshold: float = AGREEMENT_THRESHOLD,
) -> Consensus:
    if not opinions:
        return Consensus(
            decision="INSUFFICIENT",
            agreement=0.0,
            confidence=0.0,
            rationale="No specialist produced an opinion.",
            threshold=threshold,
        )

    pair_scores: List[float] = []
    for a, b in combinations(opinions, 2):
        pair_scores.append(
            0.5 * _claim_overlap(a, b) + 0.5 * _stance_score(a.stance, b.stance)
        )
    # Agreement is a property of *disagreement between agents*. With one opinion
    # there is nothing to agree with, so it must read 0.0 rather than a perfect 1.0.
    claim_agreement = round(sum(pair_scores) / len(pair_scores), 4) if pair_scores else 0.0

    verdict_scores = {"AGREE": 1.0, "PARTIAL": 0.5, "DISAGREE": 0.0}
    if critiques:
        critique_agreement = round(
            sum(verdict_scores.get(c.verdict, 0.5) for c in critiques) / len(critiques), 4
        )
    else:
        critique_agreement = claim_agreement

    agreement = round(0.7 * claim_agreement + 0.3 * critique_agreement, 4)
    conflicts = find_conflicts(opinions)

    stances = [opinion.stance for opinion in opinions]
    proceed = sum(stance == Stance.PROCEED for stance in stances)
    caution = sum(stance == Stance.CAUTION for stance in stances)
    block = sum(stance == Stance.BLOCK for stance in stances)
    insufficient = sum(stance == Stance.INSUFFICIENT for stance in stances)

    if evidence_count == 0 or insufficient == len(stances):
        decision = "INSUFFICIENT"
    elif block > 0:
        decision = "BLOCK"
    elif len(opinions) < 2:
        # No quorum: a lone specialist may not declare PROCEED on its own.
        decision = "CAUTION"
    elif conflicts and agreement < threshold:
        decision = "CAUTION"
    elif proceed > caution + block and agreement >= threshold:
        decision = "PROCEED"
    else:
        decision = "CAUTION"

    evidence_confidence = (
        min(0.95, 0.35 + 0.05 * evidence_count + 0.10 * verified_correlations)
        if evidence_count
        else 0.0
    )
    confidence = round(min(0.95, evidence_confidence * (0.6 + 0.4 * agreement)), 3)

    dissent = [
        f"{opinion.specialist}: {opinion.stance.value}"
        for opinion in opinions
        if (decision == "PROCEED" and opinion.stance in {Stance.BLOCK, Stance.CAUTION})
        or (decision == "BLOCK" and opinion.stance in {Stance.PROCEED})
    ]
    dissent += [f"unresolved conflict on '{conflict.key}'" for conflict in conflicts]
    if len(opinions) < 2:
        dissent.append("no quorum: a single specialist cannot establish agreement")

    rationale = (
        f"agreement={agreement:.3f} (claim overlap/stance {claim_agreement:.3f}, "
        f"critique verdicts {critique_agreement:.3f}); "
        f"stances proceed={proceed} caution={caution} block={block} insufficient={insufficient}; "
        f"conflicts={len(conflicts)}; evidence={evidence_count}; opinions={len(opinions)}. "
        f"confidence = evidence_confidence({evidence_confidence:.3f}) x "
        f"(0.6 + 0.4 x agreement), capped at 0.95."
    )

    return Consensus(
        decision=decision,
        agreement=agreement,
        confidence=confidence,
        conflicts=conflicts,
        dissent=dissent[:10],
        rationale=rationale,
        rounds=rounds,
        threshold=threshold,
    )


def merge_findings(
    opinions: Sequence[SpecialistOpinion], consensus: Consensus
) -> List[Dict[str, object]]:
    """One finding per claim key, with supporters and evidence unioned."""
    merged: Dict[str, Dict[str, object]] = {}
    for opinion in opinions:
        for claim in opinion.claims:
            entry = merged.get(claim.key)
            if entry is None:
                merged[claim.key] = {
                    "key": claim.key,
                    "claim": claim.text,
                    "fact_category": claim.category,
                    "evidence_ids": list(dict.fromkeys(claim.evidence_ids)),
                    "specialists": [opinion.specialist],
                    "polarity": claim.polarity.value,
                    "magnitude": claim.magnitude,
                }
            else:
                entry["evidence_ids"] = list(
                    dict.fromkeys(list(entry["evidence_ids"]) + claim.evidence_ids)  # type: ignore[arg-type]
                )
                entry["specialists"] = list(dict.fromkeys(list(entry["specialists"]) + [opinion.specialist]))  # type: ignore[arg-type]
                if claim.polarity == Polarity.REFUTE:
                    entry["polarity"] = "CONTESTED"
    contested = {conflict.key for conflict in consensus.conflicts}
    for key in contested:
        if key in merged:
            merged[key]["polarity"] = "CONTESTED"
            merged[key]["fact_category"] = "HYPOTHESIS"
    return list(merged.values())


def decision_to_status(decision: str) -> str:
    return {
        "PROCEED": "COMPLETED",
        "CAUTION": "COMPLETED",
        "BLOCK": "BLOCKED",
        "INSUFFICIENT": "NEEDS_CLARIFICATION",
    }.get(decision, "COMPLETED")
