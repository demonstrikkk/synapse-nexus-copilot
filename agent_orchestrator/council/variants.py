"""The five pipeline variants.

Each variant is a real topology over the same primitives, not a prompt tweak.
The cost column is the honest trade-off: V1 is one model call, V5 is a dozen or
more. The console shows the numbers after a run so the choice is evidence-based.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple

SPECIALIST_ROLES = ("fulfilment", "support", "finance", "risk")


@dataclass(frozen=True)
class VariantSpec:
    id: str
    name: str
    topology: str
    summary: str
    specialists: Tuple[str, ...]
    debate_rounds: int = 0
    critic: bool = False
    use_memory: bool = False
    use_rag: bool = False
    use_tool_forge: bool = False
    max_tool_calls: int = 8
    expected_llm_calls: Tuple[int, int] = (1, 1)
    cost: str = "LOW"
    best_for: str = ""

    def descriptor(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "topology": self.topology,
            "summary": self.summary,
            "specialists": list(self.specialists),
            "debate_rounds": self.debate_rounds,
            "critic": self.critic,
            "use_memory": self.use_memory,
            "use_rag": self.use_rag,
            "use_tool_forge": self.use_tool_forge,
            "max_tool_calls": self.max_tool_calls,
            "expected_llm_calls": list(self.expected_llm_calls),
            "cost": self.cost,
            "best_for": self.best_for,
        }


VARIANTS: Dict[str, VariantSpec] = {
    "v1_direct": VariantSpec(
        id="v1_direct",
        name="V1 · Direct",
        topology="single",
        summary="One generalist reads the evidence and answers. No debate, no critique.",
        specialists=("fulfilment",),
        max_tool_calls=6,
        expected_llm_calls=(1, 1),
        cost="LOW",
        best_for="Simple lookups where the answer is a single record read.",
    ),
    "v2_plan_execute": VariantSpec(
        id="v2_plan_execute",
        name="V2 · Plan → Execute",
        topology="plan_execute",
        summary="A planner names the exact reads, a bounded loop executes them, one writer summarises.",
        specialists=(),
        max_tool_calls=10,
        expected_llm_calls=(2, 3),
        cost="MEDIUM",
        best_for="Multi-record questions with a predictable shape.",
    ),
    "v3_supervisor": VariantSpec(
        id="v3_supervisor",
        name="V3 · Supervisor",
        topology="supervisor",
        summary="A supervisor routes to one or two specialists by intent, sequentially. No cross-critique.",
        specialists=("fulfilment", "support", "finance"),
        max_tool_calls=12,
        expected_llm_calls=(2, 4),
        cost="MEDIUM",
        best_for="Cross-system questions where the right lens is obvious.",
    ),
    "v4_reflexion": VariantSpec(
        id="v4_reflexion",
        name="V4 · Reflexion",
        topology="reflexion",
        summary="Supervisor + a critic that challenges claims, then one revision round before the answer.",
        specialists=("fulfilment", "support", "finance", "risk"),
        debate_rounds=1,
        critic=True,
        max_tool_calls=14,
        expected_llm_calls=(4, 6),
        cost="HIGH",
        best_for="Consequential proposals where a wrong claim is expensive.",
    ),
    "v5_council": VariantSpec(
        id="v5_council",
        name="V5 · Council",
        topology="council",
        summary=(
            "Four specialists in parallel, two cross-critique rounds, a judge that must "
            "resolve every conflict, memory and retrieval over past runs, and tool forging "
            "when a capability is missing."
        ),
        specialists=SPECIALIST_ROLES,
        debate_rounds=2,
        critic=True,
        use_memory=True,
        use_rag=True,
        use_tool_forge=True,
        max_tool_calls=18,
        expected_llm_calls=(10, 16),
        cost="VERY_HIGH",
        best_for="Ambiguous, high-stakes, or novel questions where the reasoning must survive scrutiny.",
    ),
}

DEFAULT_VARIANT = "v3_supervisor"


def get_variant(variant_id: str) -> VariantSpec:
    return VARIANTS.get(variant_id) or VARIANTS[DEFAULT_VARIANT]


def list_variants() -> List[Dict[str, object]]:
    return [VARIANTS[key].descriptor() for key in VARIANTS]
