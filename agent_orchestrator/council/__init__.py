"""Opt-in LangGraph council pipeline.

This package is additive. Importing it never changes the default investigation
path; the API surface only activates when ``NEXUS_COUNCIL_ENABLED`` is set.

Public entry points:

* ``CouncilGraph`` — the compiled LangGraph state machine.
* ``VARIANTS`` / ``list_variants`` — the five pipeline topologies.
* ``AGENT_CARDS`` — A2A-style capability cards.
* ``ForgeService`` — validated tool forging with human approval.
"""
from __future__ import annotations

from .consensus import compute_consensus, decision_to_status, merge_findings
from .graph import CouncilGraph
from .specialists import AGENT_CARDS
from .toolforge import ForgeService, catalogue_descriptors
from .types import AgentCard, Consensus, CouncilResult, ForgedToolSpec, SpecialistOpinion
from .variants import DEFAULT_VARIANT, VARIANTS, get_variant, list_variants

__all__ = [
    "AGENT_CARDS",
    "AgentCard",
    "Consensus",
    "CouncilGraph",
    "CouncilResult",
    "DEFAULT_VARIANT",
    "ForgedToolSpec",
    "ForgeService",
    "SpecialistOpinion",
    "VARIANTS",
    "catalogue_descriptors",
    "compute_consensus",
    "decision_to_status",
    "get_variant",
    "list_variants",
    "merge_findings",
]
