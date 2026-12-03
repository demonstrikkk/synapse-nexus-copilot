"""Typed contracts for the council pipeline.

Everything an agent produces is a validated model here, so a malformed or
over-reaching model response is rejected at the boundary instead of leaking into
the result. The deterministic layers (consensus, confidence, persistence) consume
these models and never free text.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

# Fact categories are shared with the investigation engine's vocabulary.
FACT_CATEGORIES = (
    "SOURCE_FACT",
    "DERIVED",
    "MODEL_INTERPRETATION",
    "HYPOTHESIS",
    "RECOMMENDATION",
    "APPROVED_ACTION",
    "VERIFIED_OUTCOME",
)


class Stance(str, Enum):
    PROCEED = "PROCEED"
    CAUTION = "CAUTION"
    BLOCK = "BLOCK"
    INSUFFICIENT = "INSUFFICIENT"


class Polarity(str, Enum):
    SUPPORT = "SUPPORT"
    REFUTE = "REFUTE"
    NEUTRAL = "NEUTRAL"


class Claim(BaseModel):
    """One assertion an agent wants to make, tied to evidence ids.

    ``key`` is a canonical subject key (for example ``stock:SKU-ROTOR-01``) so the
    consensus layer can detect two specialists asserting opposite things about
    the same subject without any natural-language inference.
    """

    key: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=600)
    category: str = "MODEL_INTERPRETATION"
    evidence_ids: List[str] = Field(default_factory=list)
    polarity: Polarity = Polarity.NEUTRAL
    magnitude: Optional[float] = None

    @field_validator("category")
    @classmethod
    def _category(cls, value: str) -> str:
        return value if value in FACT_CATEGORIES else "MODEL_INTERPRETATION"


class ToolRequest(BaseModel):
    """A capability an agent needs and the registry does not currently expose."""

    capability: str = Field(min_length=2, max_length=120)
    reason: str = Field(min_length=1, max_length=400)
    arguments: Dict[str, Any] = Field(default_factory=dict)


class SpecialistOpinion(BaseModel):
    specialist: str
    stance: Stance = Stance.CAUTION
    summary: str = ""
    claims: List[Claim] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    tool_requests: List[ToolRequest] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class Critique(BaseModel):
    from_specialist: str
    target_specialist: str
    verdict: str = "PARTIAL"  # AGREE | PARTIAL | DISAGREE
    objections: List[str] = Field(default_factory=list)
    requested_evidence: List[str] = Field(default_factory=list)
    challenged_claim_keys: List[str] = Field(default_factory=list)


class Conflict(BaseModel):
    key: str
    supporters: List[str] = Field(default_factory=list)
    refuters: List[str] = Field(default_factory=list)
    claims: List[str] = Field(default_factory=list)


class Consensus(BaseModel):
    decision: str = "INSUFFICIENT"  # PROCEED | CAUTION | BLOCK | INSUFFICIENT
    agreement: float = 0.0
    confidence: float = 0.0
    conflicts: List[Conflict] = Field(default_factory=list)
    dissent: List[str] = Field(default_factory=list)
    rationale: str = ""
    rounds: int = 0
    threshold: float = 0.0


class AgentCard(BaseModel):
    """A2A-style capability card. Honest subset, not a spec-conformance claim."""

    name: str
    role: str
    description: str
    skills: List[str] = Field(default_factory=list)
    input_modes: List[str] = Field(default_factory=lambda: ["application/json"])
    output_modes: List[str] = Field(default_factory=lambda: ["application/json"])
    protocol: str = "nexus-a2a/1"


class MessageEnvelope(BaseModel):
    """A persisted agent-to-agent message."""

    message_id: str
    run_id: str
    sender: str
    recipient: str
    performative: str  # REQUEST | INFORM | CRITIQUE | AGREE | DISAGREE | PROPOSE
    in_reply_to: Optional[str] = None
    content: Dict[str, Any] = Field(default_factory=dict)
    round: int = 0
    created_at: str = ""


class ForgedToolSpec(BaseModel):
    """A capability wrapper the council proposes because the registry lacks it.

    ``source_route`` must name a real route on the vendor adapter. The forge never
    invents vendor data; it wraps a surface that already exists.
    """

    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,60}$")
    system: str
    title: str
    description: str
    source_route: str
    method: str = "GET"
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    requested_by: str = ""
    reason: str = ""


class CouncilResult(BaseModel):
    run_id: str
    query: str
    actor: str
    variant: str
    intent: str = "unknown"
    status: str = "COMPLETED"
    headline: str = ""
    answer: str = ""
    consensus: Consensus = Field(default_factory=Consensus)
    opinions: List[SpecialistOpinion] = Field(default_factory=list)
    critiques: List[Critique] = Field(default_factory=list)
    evidence: List[Dict[str, Any]] = Field(default_factory=list)
    findings: List[Dict[str, Any]] = Field(default_factory=list)
    recommendations: List[Dict[str, Any]] = Field(default_factory=list)
    proposed_actions: List[Dict[str, Any]] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    forged_tools: List[ForgedToolSpec] = Field(default_factory=list)
    memory_hits: List[Dict[str, Any]] = Field(default_factory=list)
    usage: Dict[str, Any] = Field(default_factory=dict)
    tool_calls: int = 0
    elapsed_ms: float = 0.0
    created_at: str = ""
    model: Dict[str, Any] = Field(default_factory=dict)
    narrative_source: str = "deterministic"
