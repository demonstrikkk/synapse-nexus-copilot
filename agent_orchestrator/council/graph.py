"""The LangGraph council pipeline.

One graph, five topologies. The graph nodes are the same primitives; the variant
decides how many specialists deliberate, how many critique rounds run, and whether
memory, retrieval and tool forging are active.

    retrieve → gather → plan → deliberate → debate ─┐
                                    ↑              │
                                    └── revise ────┤
                                                   ↓
                              forge → synthesize → persist → END

The evidence comes from the proven investigation engine. The council adds
deliberation; it does not re-implement entity resolution or capability planning.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Dict, List, Optional, Sequence, TypedDict

from langgraph.graph import END, StateGraph
from pydantic import BaseModel, Field

from ..intelligence.llm import LLMClient
from . import memory
from .a2a import MessageBus
from .consensus import compute_consensus, decision_to_status, merge_findings
from .harness import ExtraRead, execute_extra_reads, gather, plan_extra_reads
from .rag import Retriever
from .specialists import build_context, critique, form_opinion
from .toolforge import ForgeService, match_request
from .types import Consensus, CouncilResult, Critique, SpecialistOpinion, Stance
from .variants import VariantSpec, get_variant


class CouncilState(TypedDict, total=False):
    run_id: str
    query: str
    actor: str
    variant: str
    started: float
    gather: Dict[str, Any]
    evidence: List[Dict[str, Any]]
    opinions: List[Dict[str, Any]]
    critiques: List[Dict[str, Any]]
    consensus: Dict[str, Any]
    rounds: int
    revised: bool
    memory_hits: List[Dict[str, Any]]
    forged: List[Dict[str, Any]]
    usage: Dict[str, Any]
    tool_calls: int
    limitations: List[str]
    answer: str
    narrative_source: str
    messages: List[Dict[str, Any]]


class JudgeOutput(BaseModel):
    answer: str = Field(description="Two to five sentences grounded only in the supplied findings.")
    cited_evidence_ids: List[str] = Field(default_factory=list)


def _merge_usage(target: Dict[str, Any], *sources: Dict[str, Any]) -> None:
    for source in sources:
        target["calls"] = int(target.get("calls", 0)) + int(source.get("calls", 0))
        for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
            target[key] = int(target.get(key, 0)) + int(source.get(key, 0))


class CouncilGraph:
    def __init__(
        self,
        *,
        engine: Any,
        registry: Any,
        llm: Optional[LLMClient] = None,
        semantic: Any = None,
        settings: Any = None,
    ) -> None:
        self.engine = engine
        self.registry = registry
        self.llm = llm
        self.settings = settings
        self.retriever = Retriever(semantic)
        self.forge = ForgeService(registry)
        self._graph = self._build()

    # ── nodes ───────────────────────────────────────────────────────────────
    async def _retrieve(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        bus = MessageBus(state["run_id"])
        if not spec.use_rag:
            bus.send(
                sender="orchestrator",
                recipient="council",
                performative="INFORM",
                content={"memory": "disabled for this variant"},
            )
            return {"memory_hits": [], "messages": bus.transcript}

        hits = await asyncio.to_thread(self.retriever.retrieve, state["query"], limit=5)
        bus.send(
            sender="orchestrator",
            recipient="council",
            performative="INFORM",
            content={"memory_hits": len(hits), "vector": self.retriever.vector_enabled},
        )
        return {"memory_hits": hits, "messages": bus.transcript}

    async def _gather(self, state: CouncilState) -> Dict[str, Any]:
        result = await gather(state["query"], state["actor"], self.engine)
        bus = MessageBus(state["run_id"])
        bus.send(
            sender="evidence_engine",
            recipient="council",
            performative="INFORM",
            content={
                "investigation_id": result.investigation_id,
                "intent": result.intent,
                "status": result.status,
                "evidence": len(result.evidence),
            },
        )
        return {
            "gather": {
                "investigation_id": result.investigation_id,
                "intent": result.intent,
                "intent_detail": result.intent_detail,
                "objective": result.objective,
                "status": result.status,
                "headline": result.headline,
                "answer": result.answer,
                "findings": result.findings,
                "recommendations": result.recommendations,
                "proposed_actions": result.proposed_actions,
                "confidence": result.confidence,
            },
            "evidence": result.evidence,
            "tool_calls": result.tool_calls,
            "limitations": list(result.limitations),
            "messages": bus.transcript,
        }

    async def _plan(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        gather_info = state.get("gather") or {}
        if spec.topology not in {"plan_execute", "council"} or gather_info.get("status") != "COMPLETED":
            return {}

        usage: Dict[str, Any] = {}
        reads = await asyncio.to_thread(
            plan_extra_reads,
            query=state["query"],
            intent=gather_info.get("intent", "unknown"),
            evidence=state.get("evidence", []),
            registry_ids=self.registry.ids(),
            llm=self.llm,
            run_id=state["run_id"],
            usage_sink=usage,
            limit=3,
        )
        if not reads:
            merged_usage = dict(state.get("usage") or {})
            _merge_usage(merged_usage, usage)
            return {"usage": merged_usage} if usage else {}

        produced = await execute_extra_reads(
            reads,
            registry=self.registry,
            investigation_id=gather_info.get("investigation_id", state["run_id"]),
            budget=spec.max_tool_calls,
            already_used=int(state.get("tool_calls") or 0),
        )
        bus = MessageBus(state["run_id"])
        for read in reads:
            bus.send(
                sender="orchestrator",
                recipient="evidence_engine",
                performative="REQUEST",
                content={"capability": read.capability, "arguments": read.arguments, "why": read.why},
            )

        merged_usage = dict(state.get("usage") or {})
        _merge_usage(merged_usage, usage)
        return {
            "evidence": list(state.get("evidence", [])) + produced,
            "tool_calls": int(state.get("tool_calls") or 0) + len(reads),
            "usage": merged_usage,
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    def _context(self, state: CouncilState) -> Dict[str, Any]:
        gather_info = state.get("gather") or {}
        return build_context(
            query=state["query"],
            intent=gather_info.get("intent", "unknown"),
            objective=gather_info.get("objective", ""),
            evidence=state.get("evidence", []),
            memory_hits=state.get("memory_hits", []),
            registry_ids=self.registry.ids(),
        )

    async def _deliberate(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        gather_info = state.get("gather") or {}
        if gather_info.get("status") != "COMPLETED" or not spec.specialists:
            return {"opinions": []}

        context = self._context(state)
        bus = MessageBus(state["run_id"])
        roles = list(spec.specialists)
        sinks = [{} for _ in roles]

        async def one(role: str, sink: Dict[str, Any]) -> SpecialistOpinion:
            return await asyncio.to_thread(
                form_opinion,
                role,
                context,
                llm=self.llm,
                usage_sink=sink,
                run_id=state["run_id"],
            )

        opinions = await asyncio.gather(*(one(role, sink) for role, sink in zip(roles, sinks)))

        for role, sink in zip(roles, sinks):
            if sink.get("calls"):
                bus.send(
                    sender=role,
                    recipient="council",
                    performative="INFORM",
                    content={"llm_calls": sink.get("calls", 0), "tokens": sink.get("total_tokens", 0)},
                )

        usage = dict(state.get("usage") or {})
        _merge_usage(usage, *sinks)
        return {
            "opinions": [opinion.model_dump() for opinion in opinions],
            "usage": usage,
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    async def _debate(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        if len(opinions) < 2 or spec.debate_rounds == 0:
            return {"critiques": []}

        context = self._context(state)
        bus = MessageBus(state["run_id"])
        sinks = [{} for _ in opinions]

        async def one(index: int, own: SpecialistOpinion) -> List[Critique]:
            others = [other for other in opinions if other.specialist != own.specialist]
            return await asyncio.to_thread(
                critique,
                own,
                others,
                context,
                llm=self.llm,
                usage_sink=sinks[index],
                run_id=state["run_id"],
            )

        batches = await asyncio.gather(*(one(i, own) for i, own in enumerate(opinions)))
        critiques: List[Critique] = [item for batch in batches for item in batch]
        for item in critiques:
            bus.send(
                sender=item.from_specialist,
                recipient=item.target_specialist,
                performative="CRITIQUE" if item.verdict != "AGREE" else "AGREE",
                content={
                    "verdict": item.verdict,
                    "objections": item.objections,
                    "challenged": item.challenged_claim_keys,
                },
                round_number=int(state.get("rounds") or 0) + 1,
            )

        usage = dict(state.get("usage") or {})
        _merge_usage(usage, *sinks)
        existing = [Critique.model_validate(item) for item in state.get("critiques", [])]
        return {
            "critiques": [item.model_dump() for item in existing + critiques],
            "rounds": int(state.get("rounds") or 0) + 1,
            "usage": usage,
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    async def _revise(self, state: CouncilState) -> Dict[str, Any]:
        """One revision pass: a specialist that was challenged may change its stance."""
        spec = get_variant(state["variant"])
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        critiques = [Critique.model_validate(item) for item in state.get("critiques", [])]
        if not opinions:
            return {}

        challenged: Dict[str, List[str]] = {}
        for item in critiques:
            if item.verdict == "DISAGREE":
                challenged.setdefault(item.target_specialist, []).extend(item.objections)

        bus = MessageBus(state["run_id"])
        revised: List[SpecialistOpinion] = []
        for opinion in opinions:
            objections = challenged.get(opinion.specialist, [])
            if not objections:
                revised.append(opinion)
                continue
            # Deterministic revision: a challenged specialist with thin evidence
            # moves to CAUTION rather than pretending the objection did not land.
            new_stance = opinion.stance
            if opinion.stance == Stance.PROCEED and len(opinion.claims) <= 1:
                new_stance = Stance.CAUTION
            updated = opinion.model_copy(
                update={
                    "stance": new_stance,
                    "summary": (opinion.summary + " Revised after challenge.").strip(),
                    "missing_evidence": list(
                        dict.fromkeys(opinion.missing_evidence + objections)
                    )[:12],
                }
            )
            bus.send(
                sender=opinion.specialist,
                recipient="council",
                performative="INFORM",
                content={"revised": True, "from": opinion.stance.value, "to": new_stance.value},
                round_number=int(state.get("rounds") or 0),
            )
            revised.append(updated)

        return {
            "opinions": [item.model_dump() for item in revised],
            "revised": True,
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    async def _consensus(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        critiques = [Critique.model_validate(item) for item in state.get("critiques", [])]
        evidence = state.get("evidence", [])
        current = [
            row
            for row in evidence
            if row.get("retrieval_status") == "CURRENT" and row.get("freshness") in {"CURRENT", "UNKNOWN"}
        ]
        consensus = compute_consensus(
            opinions,
            critiques,
            evidence_count=len(current),
            verified_correlations=0,
            rounds=int(state.get("rounds") or 0),
            threshold=0.55,
        )
        bus = MessageBus(state["run_id"])
        bus.send(
            sender="consensus",
            recipient="council",
            performative="INFORM",
            content={
                "decision": consensus.decision,
                "agreement": consensus.agreement,
                "confidence": consensus.confidence,
                "conflicts": [conflict.key for conflict in consensus.conflicts],
            },
        )
        return {
            "consensus": consensus.model_dump(),
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    async def _forge(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        if not spec.use_tool_forge:
            return {}
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        requests = [request for opinion in opinions for request in opinion.tool_requests]
        if not requests:
            return {}

        limitations = list(state.get("limitations", []))
        forged: List[Dict[str, Any]] = []
        bus = MessageBus(state["run_id"])
        known = set(self.registry.ids())

        for request in requests:
            if request.capability in known:
                continue
            entry = match_request(request)
            if entry is None:
                limitations.append(
                    f"No reviewed wrapper exists for '{request.capability}'; it needs an adapter change, not a forge."
                )
                bus.send(
                    sender="tool_forge",
                    recipient="council",
                    performative="INFORM",
                    content={"capability": request.capability, "status": "NO_CATALOGUE_ENTRY"},
                )
                continue

            if not entry.sample_arguments and entry.params:
                sample = _sample_arguments(entry, state.get("evidence", []))
                if sample:
                    entry = entry.model_copy(update={"sample_arguments": sample})

            outcome = await asyncio.to_thread(
                self.forge.forge,
                entry,
                requested_by=request.capability,
                reason=request.reason,
            )
            forged.append(
                {
                    "spec": outcome.spec.model_dump(),
                    "status": outcome.status,
                    "validation": outcome.validation,
                    "path": outcome.path,
                }
            )
            bus.send(
                sender="tool_forge",
                recipient="council",
                performative="PROPOSE",
                content={
                    "tool": outcome.spec.name,
                    "status": outcome.status,
                    "path": outcome.path,
                    "validation_ok": outcome.validation.get("ok", False),
                },
            )
            if outcome.status == "REJECTED":
                limitations.append(
                    f"Forge rejected '{outcome.spec.name}': {outcome.validation.get('detail', 'unknown reason')}"
                )

        return {
            "forged": forged,
            "limitations": limitations,
            "messages": list(state.get("messages", [])) + bus.transcript,
        }

    async def _synthesize(self, state: CouncilState) -> Dict[str, Any]:
        gather_info = state.get("gather") or {}
        if gather_info.get("status") != "COMPLETED":
            return {"answer": gather_info.get("answer", ""), "narrative_source": "deterministic"}

        consensus = Consensus.model_validate(state.get("consensus") or {})
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        findings = merge_findings(opinions, consensus)

        if self.llm is None or not self.llm.enabled:
            return {
                "answer": _deterministic_answer(consensus, findings, gather_info),
                "narrative_source": "deterministic",
            }

        usage: Dict[str, Any] = {}
        judge = await asyncio.to_thread(
            self.llm.complete_json,
            system=(
                "You write the final operations answer from a council's findings. Return only JSON. "
                "Use only the supplied findings and evidence ids. Do not change the decision, the "
                "agreement score, or the confidence. If the decision is BLOCK, say what blocked it. "
                "If it is CAUTION, state the open question. Cite evidence ids in the text."
            ),
            user=json.dumps(
                {
                    "query": state["query"],
                    "decision": consensus.decision,
                    "agreement": consensus.agreement,
                    "confidence": consensus.confidence,
                    "dissent": consensus.dissent,
                    "conflicts": [conflict.model_dump() for conflict in consensus.conflicts],
                    "findings": findings[:12],
                },
                default=str,
            ),
            schema=JudgeOutput,
            purpose="council.judge",
            investigation_id=state["run_id"],
            usage_out=usage,
        )
        merged_usage = dict(state.get("usage") or {})
        _merge_usage(merged_usage, usage)

        if judge is None:
            return {
                "answer": _deterministic_answer(consensus, findings, gather_info),
                "narrative_source": "deterministic",
                "usage": merged_usage,
            }

        allowed = {row.get("evidence_id") for row in state.get("evidence", [])}
        cited = [cid for cid in judge.cited_evidence_ids if cid in allowed]
        answer = judge.answer.strip()
        if consensus.decision == "BLOCK" and "block" not in answer.lower():
            answer = "The council blocked this action. " + answer
        return {
            "answer": answer,
            "narrative_source": "council_judge" if cited or answer else "deterministic",
            "usage": merged_usage,
        }

    async def _persist(self, state: CouncilState) -> Dict[str, Any]:
        spec = get_variant(state["variant"])
        consensus = Consensus.model_validate(state.get("consensus") or {})
        gather_info = state.get("gather") or {}
        opinions = [SpecialistOpinion.model_validate(item) for item in state.get("opinions", [])]
        findings = merge_findings(opinions, consensus) if opinions else gather_info.get("findings", [])

        result = CouncilResult(
            run_id=state["run_id"],
            query=state["query"],
            actor=state["actor"],
            variant=state["variant"],
            intent=gather_info.get("intent", "unknown"),
            status=decision_to_status(consensus.decision) if opinions else gather_info.get("status", "COMPLETED"),
            headline=gather_info.get("headline", ""),
            answer=state.get("answer") or gather_info.get("answer", ""),
            consensus=consensus,
            opinions=opinions,
            critiques=[Critique.model_validate(item) for item in state.get("critiques", [])],
            evidence=state.get("evidence", []),
            findings=findings,
            recommendations=gather_info.get("recommendations", []),
            proposed_actions=gather_info.get("proposed_actions", []),
            limitations=state.get("limitations", []),
            memory_hits=state.get("memory_hits", []),
            usage=state.get("usage", {}),
            tool_calls=int(state.get("tool_calls") or 0),
            elapsed_ms=round((time.perf_counter() - float(state.get("started") or time.perf_counter())) * 1000, 1),
            created_at=memory._now(),
            model={
                "enabled": bool(self.llm and self.llm.enabled),
                "provider": getattr(getattr(self.llm, "config", None), "provider", "none"),
                "model": getattr(getattr(self.llm, "config", None), "model", ""),
                "semantic": self.retriever.vector_enabled,
            },
            narrative_source=state.get("narrative_source", "deterministic"),
        )
        payload = result.model_dump()
        payload["forged_tools"] = state.get("forged", [])
        memory.save_run(payload)

        if spec.use_memory and opinions:
            await asyncio.to_thread(
                self.retriever.remember,
                run_id=state["run_id"],
                query=state["query"],
                headline=result.headline or result.intent,
                text=f"{consensus.decision}: {result.answer[:600]}",
            )
        return {}

    # ── wiring ──────────────────────────────────────────────────────────────
    def _after_debate(self, state: CouncilState) -> str:
        spec = get_variant(state["variant"])
        if len(state.get("opinions", [])) < 2 or not spec.critic:
            return "consensus"
        return "revise"

    def _after_revise(self, state: CouncilState) -> str:
        spec = get_variant(state["variant"])
        if int(state.get("rounds") or 0) < spec.debate_rounds:
            return "debate"
        return "consensus"

    def _build(self):
        builder = StateGraph(CouncilState)
        builder.add_node("retrieve", self._retrieve)
        builder.add_node("gather", self._gather)
        builder.add_node("plan", self._plan)
        builder.add_node("deliberate", self._deliberate)
        builder.add_node("debate", self._debate)
        builder.add_node("revise", self._revise)
        builder.add_node("consensus", self._consensus)
        builder.add_node("forge", self._forge)
        builder.add_node("synthesize", self._synthesize)
        builder.add_node("persist", self._persist)

        builder.set_entry_point("retrieve")
        builder.add_edge("retrieve", "gather")
        builder.add_edge("gather", "plan")
        builder.add_edge("plan", "deliberate")
        builder.add_edge("deliberate", "debate")
        builder.add_conditional_edges(
            "debate",
            self._after_debate,
            {"revise": "revise", "consensus": "consensus"},
        )
        builder.add_conditional_edges(
            "revise",
            self._after_revise,
            {"debate": "debate", "consensus": "consensus"},
        )
        builder.add_edge("consensus", "forge")
        builder.add_edge("forge", "synthesize")
        builder.add_edge("synthesize", "persist")
        builder.add_edge("persist", END)
        return builder.compile()

    async def run(self, query: str, actor: str, *, variant: str, run_id: str) -> Dict[str, Any]:
        initial: CouncilState = {
            "run_id": run_id,
            "query": query,
            "actor": actor,
            "variant": get_variant(variant).id,
            "started": time.perf_counter(),
            "evidence": [],
            "opinions": [],
            "critiques": [],
            "rounds": 0,
            "memory_hits": [],
            "forged": [],
            "usage": {},
            "tool_calls": 0,
            "limitations": [],
            "messages": [],
        }
        await self._graph.ainvoke(initial, config={"recursion_limit": 25})
        stored = memory.get_run(run_id) or {}
        if not stored:
            raise RuntimeError("Council run finished without a persisted result.")
        return stored


def _sample_arguments(entry: Any, evidence: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Pick a real record id from evidence so the live forge check is meaningful."""
    for row in evidence:
        record_id = str(row.get("record_id") or "")
        if not record_id.isdigit():
            continue
        if entry.system == "dolibarr" and entry.client_method == "product_suppliers":
            if str(row.get("tool", "")).endswith("get_product") or row.get("record_type") == "product":
                return {"product_id": int(record_id)}
        if entry.system == "dolibarr" and entry.client_method == "get_order_lines":
            if str(row.get("tool", "")).endswith("get_sales_order"):
                return {"order_id": int(record_id)}
    return {}


def _deterministic_answer(
    consensus: Consensus, findings: Sequence[Dict[str, Any]], gather_info: Dict[str, Any]
) -> str:
    parts: List[str] = []
    if consensus.decision:
        parts.append(
            f"Council decision: {consensus.decision} (agreement {consensus.agreement:.2f}, "
            f"confidence {consensus.confidence:.2f})."
        )
    for finding in findings[:6]:
        ids = ", ".join(finding.get("evidence_ids") or []) or "no evidence"
        parts.append(f"[{finding.get('fact_category')}] {finding.get('claim')} ({ids})")
    if consensus.dissent:
        parts.append("Open points: " + "; ".join(consensus.dissent[:3]) + ".")
    if not findings:
        parts.append(gather_info.get("answer", "") or "No evidence was retrieved.")
    return "\n".join(part for part in parts if part)
