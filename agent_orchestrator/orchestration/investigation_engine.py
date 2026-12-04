"""Evidence-driven investigation engine.

Four reusable investigation capabilities run against live external records:

1. ``fulfilment_investigation`` — why is an order/customer fulfilment delayed?
2. ``inventory_procurement`` — what stock is at risk and what should be bought?
3. ``customer_360`` — consolidated Dolibarr + Gitea customer profile.
4. ``support_escalation`` — is a support issue connected to an order problem?
5. ``blast_radius`` — which orders and customers are exposed by a named issue?

The engine is bounded (tool-call, step and time limits), emits durable events,
and produces findings that are explicitly classified as source facts, derived
calculations, hypotheses or recommendations. Nothing is fabricated: when a
source is unavailable the investigation records ``UNAVAILABLE`` evidence and a
limitation instead of inventing a value.
"""
from __future__ import annotations

import json
import asyncio
import logging
import re
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional

from pydantic import BaseModel, Field

from ..config import Limits
from ..control_db import get_conn, utc_now
from ..evidence import model as evidence_model
from ..integrations.dolibarr_client import DolibarrClient, DolibarrError
from ..integrations.gitea_client import GiteaClient, GiteaError
from ..intelligence import entity_resolution
from ..intelligence.intent import IntentResult, classify
from ..intelligence.llm import LLMClient
from ..persistence import repository
from . import adaptive
from .capabilities import CapabilityError, CapabilityRegistry, ToolResult, known_capability_ids

LOGGER = logging.getLogger(__name__)

Emit = Optional[Callable[[str, Dict[str, Any]], Awaitable[None]]]

CUSTOMER_LABEL_PREFIX = "cust:"


class Narrative(BaseModel):
    summary: str = Field(description="Two to four sentences grounded only in the supplied evidence.")
    cited_evidence_ids: List[str] = Field(default_factory=list)


class InvestigationEngine:
    def __init__(
        self,
        dolibarr: DolibarrClient,
        gitea: Optional[GiteaClient],
        *,
        llm: Optional[LLMClient] = None,
        registry: Optional[CapabilityRegistry] = None,
        limits: Optional[Limits] = None,
        semantic: Optional[Any] = None,
        read_mode: str = "auto",
    ):
        from .capabilities import build_capabilities

        self.dolibarr = dolibarr
        self.gitea = gitea
        self.llm = llm
        self.semantic = semantic
        self.read_mode = read_mode
        self.limits = limits or Limits()
        self.registry = registry or CapabilityRegistry(
            build_capabilities(dolibarr, gitea),
            timeout_seconds=min(25.0, self.limits.max_seconds),
            max_concurrent=self.limits.max_concurrent_calls,
        )
        if read_mode == "strict_synapse":
            # Strict mode must not even hold a direct-adapter capability: every
            # read has to go through an approved Synapse tool.
            self.registry.keep_only_mcp()

    # ------------------------------------------------------------------ public
    def _resolution_clients(self) -> tuple[Any, Any]:
        """Vendor-read objects used by entity resolution.

        Strict mode uses the capability reader so every lookup goes through an
        approved Synapse tool; every other mode keeps the direct adapter path.
        """
        if self.read_mode == "strict_synapse":
            from .capabilities import CapabilityReader

            reader = CapabilityReader(self.registry)
            gitea = reader if self.registry.get("gitea.list_issues") else None
            return reader, gitea
        return self.dolibarr, self.gitea

    async def run(
        self,
        query: str,
        actor: str,
        *,
        emit: Emit = None,
        investigation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        inv_id = investigation_id or f"INV-{uuid.uuid4().hex[:8].upper()}"
        started = time.perf_counter()
        state: Dict[str, Any] = {
            "investigation_id": inv_id,
            "query": query,
            "actor": actor,
            "evidence": [],
            "steps": [],
            "findings": [],
            "correlations": [],
            "recommendations": [],
            "proposed_actions": [],
            "limitations": [],
            "tool_calls": 0,
            "started_at": utc_now(),
        }

        await self._emit(inv_id, "investigation.started", {"query": query, "actor": actor}, emit)
        # Insert the parent row before any evidence so foreign keys are valid
        # while the investigation is still running.
        self._begin(inv_id, query, state["started_at"])
        intent = classify(query, self.llm, investigation_id=inv_id, semantic=self.semantic)
        state["intent"] = intent.model_dump()
        state["capability_registry_version"] = getattr(self.registry, "version", 0)
        await self._emit(inv_id, "intent.classified", intent.model_dump(), emit)

        if intent.requires_clarification or intent.intent == "unknown":
            return self._finish_clarification(inv_id, state, intent, emit)

        await self._emit(
            inv_id,
            "investigation.plan_created",
            {
                "intent": intent.intent,
                "objective": intent.objective,
                "max_tool_calls": self.limits.max_tool_calls,
                "max_seconds": self.limits.max_seconds,
                "capabilities": self.registry.ids(),
                "capability_registry_version": getattr(self.registry, "version", 0),
                "read_mode": getattr(self, "read_mode", "auto"),
            },
            emit,
        )

        try:
            if intent.intent == "fulfilment_investigation":
                await self._fulfilment(state, intent, emit)
            elif intent.intent == "inventory_procurement":
                await self._inventory(state, intent, emit)
            elif intent.intent == "customer_360":
                await self._customer_360(state, intent, emit)
            elif intent.intent == "support_escalation":
                await self._support_escalation(state, intent, emit)
            elif intent.intent == "blast_radius":
                await self._blast_radius(state, intent, emit)
        except Exception as exc:  # never lose the partial evidence trail
            state["limitations"].append(f"Investigation stopped early: {exc}")
            await self._emit(inv_id, "investigation.failed", {"error": str(exc)}, emit)

        # Bounded adaptive pass. The fixed workflow stays authoritative; this
        # only fills evidence gaps with review-approved capabilities and records
        # where the answer is still incomplete.
        try:
            await self._adaptive_pass(state, intent, emit)
        except Exception as exc:  # an adaptive failure must not lose the answer
            state["limitations"].append(f"Adaptive pass skipped: {exc}")

        result = self._build_result(state, intent, elapsed_ms=round((time.perf_counter() - started) * 1000, 1))
        self._persist(inv_id, state, result)
        await self._emit(inv_id, "recommendation.created", {"recommendations": result["recommendations"]}, emit)
        await self._emit(inv_id, "investigation.completed", {"status": result["status"], "confidence": result["confidence"]}, emit)
        return result

    # ------------------------------------------------------------------ events
    async def _emit(self, inv_id: str, event_type: str, payload: Dict[str, Any], emit: Emit) -> None:
        event = repository.record_investigation_event(inv_id, event_type, payload)
        if emit is not None:
            await emit(event_type, {**payload, "sequence": event["sequence"], "timestamp": event["timestamp"]})

    # -------------------------------------------------------------- capability
    async def _call(
        self,
        state: Dict[str, Any],
        capability_id: str,
        arguments: Dict[str, Any],
        emit: Emit,
        *,
        required: bool = True,
    ) -> Optional[ToolResult]:
        inv_id = state["investigation_id"]
        if state["tool_calls"] >= self.limits.max_tool_calls:
            state["limitations"].append(f"Tool-call budget of {self.limits.max_tool_calls} reached before {capability_id}.")
            return None
        state["tool_calls"] += 1
        sequence = len(state["steps"]) + 1
        started = time.perf_counter()
        await self._emit(inv_id, "tool.call_started", {"capability": capability_id, "arguments": arguments, "step": sequence}, emit)
        capability = self.registry.get(capability_id)
        attempted_provenance = capability.provenance if capability else "direct_adapter"
        try:
            result = await self.registry.invoke(capability_id, arguments)
        except (CapabilityError, Exception) as exc:
            latency = round((time.perf_counter() - started) * 1000, 1)
            record = evidence_model.build_evidence(
                investigation_id=inv_id,
                integration_id=capability_id.split(".")[0],
                source_system=capability_id.split(".")[0],
                record_type="unavailable",
                source_record_id=json.dumps(arguments, default=str)[:200],
                tool=capability_id,
                observed={
                    "error": str(exc),
                    "attempted_provenance": attempted_provenance,
                    "attempted_capability": capability_id,
                },
                provenance=attempted_provenance,
                retrieval_status=evidence_model.UNAVAILABLE,
                fact_classification=evidence_model.SOURCE_FACT,
            )
            evidence_model.persist_evidence(record)
            state["evidence"].append(record.to_dict())
            state["steps"].append(
                {
                    "step": sequence,
                    "capability": capability_id,
                    "arguments": arguments,
                    "status": "FAILED",
                    "latency_ms": latency,
                    "evidence_id": record.evidence_id,
                    "error": str(exc),
                }
            )
            repository.record_investigation_step(
                investigation_id=inv_id,
                sequence=sequence,
                capability=capability_id,
                arguments=arguments,
                status="FAILED",
                latency_ms=latency,
                evidence_id=record.evidence_id,
                error=str(exc),
            )
            state["limitations"].append(f"{capability_id} was unavailable: {exc}")
            await self._emit(
                inv_id,
                "tool.call_failed",
                {"capability": capability_id, "error": str(exc), "evidence_id": record.evidence_id, "step": sequence},
                emit,
            )
            if required:
                return None
            return None

        latency = round((time.perf_counter() - started) * 1000, 1)
        record = evidence_model.build_evidence(
            investigation_id=inv_id,
            integration_id=capability_id.split(".")[0],
            source_system=capability_id.split(".")[0],
            record_type=result.record_type,
            source_record_id=result.record_id,
            tool=capability_id,
            observed={
                "record_type": result.record_type,
                "fact_classification": evidence_model.SOURCE_FACT,
                "observed": result.data,
            },
            source_updated_at=result.source_updated_at,
            provenance=result.provenance,
        )
        evidence_model.persist_evidence(record)
        state["evidence"].append(record.to_dict())
        state["steps"].append(
            {
                "step": sequence,
                "capability": capability_id,
                "arguments": arguments,
                "status": "SUCCEEDED",
                "latency_ms": latency,
                "evidence_id": record.evidence_id,
            }
        )
        repository.record_investigation_step(
            investigation_id=inv_id,
            sequence=sequence,
            capability=capability_id,
            arguments=arguments,
            status="SUCCEEDED",
            latency_ms=latency,
            evidence_id=record.evidence_id,
            error=None,
        )
        await self._emit(
            inv_id,
            "evidence.created",
            {
                "evidence_id": record.evidence_id,
                "capability": capability_id,
                "record_type": result.record_type,
                "record_id": result.record_id,
                "freshness": record.freshness,
                "provenance": record.provenance,
                "step": sequence,
            },
            emit,
        )
        await self._emit(
            inv_id,
            "tool.call_completed",
            {"capability": capability_id, "evidence_id": record.evidence_id, "latency_ms": latency, "step": sequence},
            emit,
        )
        return result

    # ------------------------------------------------------- adaptive discovery
    def _select_discovered_capability(
        self,
        state: Dict[str, Any],
        *,
        system: str,
        keywords: tuple,
        exclude: tuple = (),
    ) -> Optional[Dict[str, Any]]:
        """Pick an enabled, reviewed capability that was not in the source contract.

        The selector deliberately ignores the hand-written capabilities: those are
        already used by the fixed workflow. It matches on the descriptor Synapse
        actually returned (id, title, description), so a newly discovered tool can
        take part without editing a tool list.
        """
        used = {str(step.get("capability")) for step in state.get("steps", [])}
        for descriptor in self.registry.descriptors():
            capability_id = str(descriptor.get("id") or "")
            if descriptor.get("system") != system or not descriptor.get("read_only", True):
                continue
            if capability_id in known_capability_ids() or capability_id in used or capability_id in exclude:
                continue
            haystack = " ".join(
                str(descriptor.get(key) or "") for key in ("id", "title", "description")
            ).lower()
            if any(keyword in haystack for keyword in keywords):
                return descriptor
        return None

    @staticmethod
    def _arguments_for_descriptor(descriptor: Dict[str, Any]) -> Dict[str, Any]:
        properties = (descriptor.get("input_schema") or {}).get("properties") or {}
        arguments: Dict[str, Any] = {}
        if "limit" in properties:
            arguments["limit"] = 200
        return arguments

    async def _augment_with_discovered_capability(
        self,
        state: Dict[str, Any],
        emit: Emit,
        *,
        system: str,
        keywords: tuple,
        finding_type: str,
        exclude: tuple = (),
    ) -> Optional[ToolResult]:
        """Invoke one reviewed discovered capability and cite its output as evidence."""
        descriptor = self._select_discovered_capability(
            state, system=system, keywords=keywords, exclude=exclude
        )
        if descriptor is None:
            return None
        capability_id = str(descriptor["id"])
        result = await self._call(
            state,
            capability_id,
            self._arguments_for_descriptor(descriptor),
            emit,
            required=False,
        )
        if result is None:
            return None
        rows = _rows(result)
        evidence_ids = _evidence_for(state, capability_id)
        state.setdefault("discovered_capabilities", []).append(
            {
                "capability": capability_id,
                "title": descriptor.get("title"),
                "provenance": descriptor.get("provenance"),
                "records": len(rows),
                "evidence_ids": evidence_ids,
            }
        )
        state["findings"].append(
            _finding(
                finding_type,
                evidence_model.SOURCE_FACT,
                "HIGH" if rows else "INFO",
                f"Reviewed discovered capability {capability_id} returned {len(rows)} matching record(s).",
                evidence_ids,
                0.75 if rows else 0.1,
                {
                    "capability": capability_id,
                    "records": len(rows),
                    "provenance": descriptor.get("provenance"),
                },
            )
        )
        return result

    # --------------------------------------------------------------- workflows
    async def _fulfilment(self, state: Dict[str, Any], intent: IntentResult, emit: Emit) -> None:
        entities = intent.entities
        resolution: Optional[entity_resolution.Resolution] = None
        matched_order: Optional[Dict[str, Any]] = None

        order_ref = entities.get("order_ref")
        if order_ref:
            result = await self._call(
                state, "dolibarr.list_sales_orders", {"limit": 100}, emit, required=False
            )
            for row in _rows(result):
                if _norm(row.get("ref")) == _norm(order_ref):
                    matched_order = row
                    break
            if matched_order and matched_order.get("customer_id"):
                dolibarr_reader, gitea_reader = self._resolution_clients()
                resolution = entity_resolution.resolve_customer(
                    dolibarr_reader, gitea_reader, customer_id=str(matched_order["customer_id"])
                )
                if resolution.customer:
                    resolution.notes.append(f"Resolved from sales order {matched_order.get('ref')}.")

        if resolution is None:
            dolibarr_reader, gitea_reader = self._resolution_clients()
            resolution = entity_resolution.resolve_customer(
                dolibarr_reader,
                gitea_reader,
                name=entities.get("customer_name"),
                email=entities.get("customer_email"),
                code=entities.get("customer_code"),
            )
        state["resolution"] = resolution.to_dict()
        await self._emit(state["investigation_id"], "entity.resolved", resolution.to_dict(), emit)

        if resolution.status == entity_resolution.AMBIGUOUS:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {
                "question": "Multiple customers matched. Which one did you mean?",
                "candidates": resolution.candidates,
            }
            return
        if resolution.status == entity_resolution.NOT_FOUND:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {
                "question": (
                    f"I could not resolve the customer "
                    f"'{entities.get('customer_name') or entities.get('customer_email') or entities.get('customer_code') or order_ref}' "
                    "in Dolibarr. Provide the exact customer code, name, email, or sales order reference."
                ),
                "candidates": [],
            }
            return

        customer_id = resolution.customer_id
        customer_name = resolution.customer_name

        orders_result = await self._call(
            state, "dolibarr.list_sales_orders", {"customer_id": int(customer_id), "limit": 15}, emit
        )
        orders = _rows(orders_result)
        if matched_order and all(order.get("id") != matched_order.get("id") for order in orders):
            orders.insert(0, matched_order)
        state["orders"] = orders

        order_details: List[Dict[str, Any]] = []
        for order in orders[:5]:
            detail = await self._call(
                state, "dolibarr.get_sales_order", {"order_id": int(order["id"])}, emit, required=False
            )
            if detail:
                order_details.append(detail.data)
        state["order_details"] = order_details

        products = await self._products_for_orders(state, order_details, emit)
        state["products"] = products

        issues = await self._customer_issues(state, resolution, emit)
        state["issues"] = issues

        correlations = self._correlate_customer(resolution, orders, issues)
        state["correlations"] = correlations

        open_orders = [o for o in orders if str(o.get("status")) not in {"CLOSED", "CANCELED"}]
        shortfalls = _shortfalls(order_details, products)
        open_issues = [i for i in issues if str(i.get("state")) != "closed"]
        high_issues = [i for i in open_issues if _priority(i) == "high"]

        order_evidence = _evidence_for(state, "dolibarr.list_sales_orders") or []
        product_evidence = _evidence_for(state, "dolibarr.get_product") or []
        issue_evidence = _evidence_for(state, "gitea.list_issues") or []

        state["findings"].extend(
            [
                _finding(
                    "fulfilment",
                    evidence_model.SOURCE_FACT,
                    "HIGH" if open_orders else "INFO",
                    f"Dolibarr returned {len(orders)} sales order(s) for {customer_name}; {len(open_orders)} are not closed.",
                    order_evidence + (_evidence_for(state, "dolibarr.get_sales_order") or []),
                    0.6 if open_orders else 0.1,
                    {"orders": len(orders), "open_orders": len(open_orders)},
                ),
                _finding(
                    "inventory",
                    evidence_model.SOURCE_FACT,
                    "HIGH" if shortfalls else "INFO",
                    f"{len(shortfalls)} order line(s) exceed the current stock on hand for that product.",
                    product_evidence,
                    0.7 if shortfalls else 0.1,
                    {"shortfall_lines": len(shortfalls)},
                ),
                _finding(
                    "support",
                    evidence_model.SOURCE_FACT,
                    "HIGH" if high_issues else ("MEDIUM" if open_issues else "INFO"),
                    f"Gitea returned {len(issues)} issue(s) linked to this customer; {len(open_issues)} are open and {len(high_issues)} carry the high-priority label.",
                    issue_evidence,
                    0.5 if open_issues else 0.1,
                    {"issues": len(issues), "open": len(open_issues), "high_priority": len(high_issues)},
                ),
            ]
        )

        if shortfalls and open_orders:
            state["findings"].append(
                _finding(
                    "root_cause",
                    evidence_model.HYPOTHESIS,
                    "MEDIUM",
                    "The delay is consistent with a stock shortfall on ordered items, but supplier lead time was not available to confirm causation.",
                    product_evidence,
                    0.55,
                    {"shortfall_lines": len(shortfalls)},
                )
            )
        if open_issues:
            issue = (high_issues or open_issues)[0]
            state["recommendations"].append(
                {
                    "recommendation_id": f"REC-{uuid.uuid4().hex[:6].upper()}",
                    "summary": f"Record the Dolibarr fulfilment findings on Gitea issue #{issue.get('number')}.",
                    "rationale": "An open support issue is linked to a customer with open orders and stock pressure.",
                    "risk": "LOW",
                    "evidence_ids": issue_evidence + order_evidence,
                }
            )
            state["proposed_actions"].append(
                {
                    "action_id": f"ACT-{uuid.uuid4().hex[:6].upper()}",
                    "action_type": "gitea.comment_issue",
                    "target_system": "gitea",
                    "target_record": str(issue.get("number")),
                    "parameters": {
                        "number": int(issue.get("number")),
                        "body": self._action_note(state, "Fulfilment investigation"),
                    },
                    "rationale": f"Issue #{issue.get('number')} is open and linked to this customer's delayed fulfilment.",
                    "requires_approval": True,
                }
            )
        elif shortfalls:
            shortfall = sorted(shortfalls, key=lambda row: row["gap"], reverse=True)[0]
            supplier = await self._supplier_for_product(shortfall["product_id"])
            if supplier:
                state["recommendations"].append(
                    {
                        "recommendation_id": f"REC-{uuid.uuid4().hex[:6].upper()}",
                        "summary": f"Raise a draft supplier order for {int(shortfall['gap'])} x {shortfall['product_ref']} from {supplier['supplier_name'] or supplier['supplier_id']}.",
                        "rationale": "The ordered quantity exceeds stock on hand for an open sales order.",
                        "risk": "MEDIUM",
                        "evidence_ids": product_evidence,
                    }
                )
                state["proposed_actions"].append(
                    {
                        "action_id": f"ACT-{uuid.uuid4().hex[:6].upper()}",
                        "action_type": "dolibarr.create_supplier_order",
                        "target_system": "dolibarr",
                        "target_record": "new Supplier Order",
                        "parameters": {
                            "supplier_id": supplier["supplier_id"],
                            "supplier_name": supplier["supplier_name"],
                            "lines": [
                                {
                                    "product_id": shortfall["product_id"],
                                    "product_ref": shortfall["product_ref"],
                                    "qty": shortfall["gap"],
                                    "unit_price": supplier["buy_price"],
                                }
                            ],
                            "note": self._action_note(
                    state,
                    "Fulfilment replenishment",
                    closing="Human approval was recorded before this draft supplier order was created.",
                ),
                        },
                        "rationale": "Low stock on a product required by the customer's open orders.",
                        "requires_approval": True,
                    }
                )
            else:
                state["limitations"].append(
                    f"{shortfall['product_ref']} is short but no supplier purchase price is linked to it in Dolibarr, so no supplier order could be proposed."
                )

        state["headline"] = f"Fulfilment investigation for {customer_name}"
        state["summary_facts"] = {
            "orders": len(orders),
            "open_orders": len(open_orders),
            "shortfall_lines": len(shortfalls),
            "issues": len(issues),
            "open_issues": len(open_issues),
        }

    async def _inventory(self, state: Dict[str, Any], intent: IntentResult, emit: Emit) -> None:
        products_result = await self._call(state, "dolibarr.list_products", {"limit": 100}, emit)
        products = _rows(products_result)
        state["products"] = products

        # If an operator has reviewed a newly discovered stock-risk capability,
        # use it as an additional, independently cited view. The fixed workflow
        # below still computes the deterministic result, so a missing discovery
        # never weakens the answer.
        await self._augment_with_discovered_capability(
            state,
            emit,
            system="dolibarr",
            keywords=("stock", "shortage", "reorder", "risk"),
            finding_type="discovered_stock_risk",
        )

        low = [
            p
            for p in products
            if _num(p.get("reorder_level")) > 0 and _num(p.get("stock")) <= _num(p.get("reorder_level"))
        ]

        orders_result = await self._call(
            state, "dolibarr.list_sales_orders", {"limit": 25}, emit, required=False
        )
        orders = _rows(orders_result)
        affected: List[Dict[str, Any]] = []
        low_ids = {p.get("id") for p in low}
        for order in orders[:10]:
            detail = await self._call(
                state, "dolibarr.get_sales_order", {"order_id": int(order["id"])}, emit, required=False
            )
            if not detail:
                continue
            ids = {line.get("product_id") for line in detail.data.get("lines") or []}
            if ids & low_ids:
                affected.append(detail.data)
        state["affected_orders"] = affected

        suppliers_result = await self._call(
            state, "dolibarr.list_suppliers", {"limit": 25}, emit, required=False
        )
        suppliers = _rows(suppliers_result)
        state["suppliers"] = suppliers

        exposure = 0.0
        for row in low:
            qty = max(_num(row.get("reorder_level")) * 2 - _num(row.get("stock")), 1)
            supplier = await self._supplier_for_product(row.get("id"), state=state, emit=emit)
            rate = (supplier or {}).get("buy_price") or _num(row.get("price"))
            exposure += qty * rate

        product_evidence = _evidence_for(state, "dolibarr.list_products") or []
        state["findings"].append(
            _finding(
                "inventory",
                evidence_model.SOURCE_FACT,
                "HIGH" if low else "INFO",
                f"{len(low)} of {len(products)} product(s) are at or below their reorder level.",
                product_evidence,
                0.75 if low else 0.1,
                {"low_stock_products": len(low), "total_products": len(products)},
            )
        )
        state["findings"].append(
            _finding(
                "procurement",
                evidence_model.DERIVED,
                "MEDIUM" if low else "INFO",
                f"Deterministic replenishment exposure is {exposure:.2f} using (2 x reorder level - stock) x supplier buy price.",
                product_evidence,
                0.5 if low else 0.1,
                {"exposure": round(exposure, 2), "currency_note": "Dolibarr product currency"},
            )
        )
        if affected:
            state["findings"].append(
                _finding(
                    "impact",
                    evidence_model.SOURCE_FACT,
                    "HIGH",
                    f"{len(affected)} open sales order(s) contain at least one product that is at or below its reorder level.",
                    _evidence_for(state, "dolibarr.get_sales_order") or [],
                    0.7,
                    {"affected_orders": len(affected)},
                )
            )

        if low:
            top = sorted(low, key=lambda r: _num(r.get("stock")) - _num(r.get("reorder_level")))[0]
            product_ref = str(top.get("ref"))
            product_id = top.get("id")
            supplier = await self._supplier_for_product(product_id, state=state, emit=emit)
            qty = max(_num(top.get("reorder_level")) * 2 - _num(top.get("stock")), 1)
            state["recommendations"].append(
                {
                    "recommendation_id": f"REC-{uuid.uuid4().hex[:6].upper()}",
                    "summary": f"Create a draft supplier order for {int(qty)} x {product_ref}"
                    + (f" from {supplier.get('supplier_name')}" if supplier else ""),
                    "rationale": "This product has the largest negative gap between stock on hand and reorder level.",
                    "risk": "MEDIUM",
                    "evidence_ids": product_evidence,
                }
            )
            if supplier and supplier.get("supplier_id"):
                state["proposed_actions"].append(
                    {
                        "action_id": f"ACT-{uuid.uuid4().hex[:6].upper()}",
                        "action_type": "dolibarr.create_supplier_order",
                        "target_system": "dolibarr",
                        "target_record": "new Supplier Order",
                        "parameters": {
                            "supplier_id": supplier["supplier_id"],
                            "supplier_name": supplier.get("supplier_name") or "",
                            "lines": [
                                {
                                    "product_id": product_id,
                                    "product_ref": product_ref,
                                    "qty": qty,
                                    "unit_price": supplier.get("buy_price") or _num(top.get("price")),
                                }
                            ],
                            "note": self._action_note(
                    state,
                    "Inventory replenishment",
                    closing="Human approval was recorded before this draft supplier order was created.",
                ),
                        },
                        "rationale": f"{product_ref} is at or below its reorder level.",
                        "requires_approval": True,
                    }
                )
            else:
                state["limitations"].append(
                    f"Stock exposure is confirmed for {product_ref}, but a draft supplier order cannot be prepared because no verified product-to-supplier relationship was found in Dolibarr."
                )

        state["headline"] = f"Inventory and procurement exposure ({len(low)} low-stock products)"
        state["summary_facts"] = {
            "products": len(products),
            "low_stock_products": len(low),
            "affected_orders": len(affected),
            "exposure": round(exposure, 2),
        }

    async def _customer_360(self, state: Dict[str, Any], intent: IntentResult, emit: Emit) -> None:
        entities = intent.entities
        dolibarr_reader, gitea_reader = self._resolution_clients()
        resolution = entity_resolution.resolve_customer(
            dolibarr_reader,
            gitea_reader,
            name=entities.get("customer_name"),
            email=entities.get("customer_email"),
            code=entities.get("customer_code"),
        )
        state["resolution"] = resolution.to_dict()
        await self._emit(state["investigation_id"], "entity.resolved", resolution.to_dict(), emit)
        if resolution.status in {entity_resolution.AMBIGUOUS, entity_resolution.NOT_FOUND}:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {
                "question": "Which customer should the profile be built for?",
                "candidates": resolution.candidates,
            }
            return

        customer_id = resolution.customer_id
        customer_name = resolution.customer_name
        detail = await self._call(
            state, "dolibarr.get_customer", {"customer_id": int(customer_id)}, emit, required=False
        )
        state["customer"] = detail.data if detail else resolution.customer

        orders_result = await self._call(
            state, "dolibarr.list_sales_orders", {"customer_id": int(customer_id), "limit": 25}, emit
        )
        orders = _rows(orders_result)
        state["orders"] = orders

        order_details: List[Dict[str, Any]] = []
        for order in orders[:5]:
            detail_row = await self._call(
                state, "dolibarr.get_sales_order", {"order_id": int(order["id"])}, emit, required=False
            )
            if detail_row:
                order_details.append(detail_row.data)
        products = await self._products_for_orders(state, order_details, emit)

        issues = await self._customer_issues(state, resolution, emit)
        state["issues"] = issues

        open_issues = [i for i in issues if str(i.get("state")) != "closed"]
        high = [i for i in open_issues if _priority(i) == "high"]
        total_value = sum(_num(o.get("total_ht")) for o in orders)
        shortfalls = _shortfalls(order_details, products)

        state["findings"].extend(
            [
                _finding(
                    "profile",
                    evidence_model.SOURCE_FACT,
                    "INFO",
                    f"Dolibarr customer {customer_name} ({resolution.customer_code or customer_id}) has {len(orders)} sales order(s) totalling {total_value:.2f} and {len(shortfalls)} stock shortfall line(s).",
                    (_evidence_for(state, "dolibarr.get_customer") or [])
                    + (_evidence_for(state, "dolibarr.list_sales_orders") or []),
                    0.2,
                    {"orders": len(orders), "order_value": round(total_value, 2)},
                ),
                _finding(
                    "service_risk",
                    evidence_model.SOURCE_FACT,
                    "HIGH" if high else ("MEDIUM" if open_issues else "INFO"),
                    f"Gitea has {len(issues)} issue(s) for this customer, {len(open_issues)} open and {len(high)} high priority.",
                    _evidence_for(state, "gitea.list_issues") or [],
                    0.6 if high else 0.2,
                    {"issues": len(issues), "open": len(open_issues), "high_priority": len(high)},
                ),
            ]
        )
        if high:
            issue = high[0]
            state["recommendations"].append(
                {
                    "recommendation_id": f"REC-{uuid.uuid4().hex[:6].upper()}",
                    "summary": f"Post the Dolibarr order and stock context on Gitea issue #{issue.get('number')}.",
                    "rationale": "A high-priority open issue coexists with active order exposure.",
                    "risk": "LOW",
                    "evidence_ids": _evidence_for(state, "gitea.list_issues") or [],
                }
            )
            state["proposed_actions"].append(
                {
                    "action_id": f"ACT-{uuid.uuid4().hex[:6].upper()}",
                    "action_type": "gitea.comment_issue",
                    "target_system": "gitea",
                    "target_record": str(issue.get("number")),
                    "parameters": {
                        "number": int(issue.get("number")),
                        "body": self._action_note(state, "Customer 360 review"),
                    },
                    "rationale": f"Issue #{issue.get('number')} is high priority for an active customer.",
                    "requires_approval": True,
                }
            )
        state["headline"] = f"Customer 360: {customer_name}"
        state["summary_facts"] = {
            "orders": len(orders),
            "order_value": round(total_value, 2),
            "shortfall_lines": len(shortfalls),
            "issues": len(issues),
            "open_issues": len(open_issues),
        }

    async def _support_escalation(self, state: Dict[str, Any], intent: IntentResult, emit: Emit) -> None:
        if not self.gitea:
            state["limitations"].append("Gitea is not configured, so support escalation cannot run.")
            state["status"] = "FAILED"
            return

        entities = intent.entities
        issue: Optional[Dict[str, Any]] = None
        if entities.get("issue_ref"):
            try:
                issue_number = int(entities["issue_ref"])
            except (TypeError, ValueError):
                issue_number = None
            if issue_number:
                result = await self._call(state, "gitea.get_issue", {"number": issue_number}, emit)
                issue = result.data if result else None
        if issue is None:
            customer_code = entities.get("customer_code")
            customer_name = entities.get("customer_name")
            customer_email = entities.get("customer_email")
            # Resolve a named customer to its Dolibarr code so the Gitea label
            # can be used as the filter. Never fall back to a global ranking.
            if not customer_code and (customer_name or customer_email):
                dolibarr_reader, gitea_reader = self._resolution_clients()
                hint = entity_resolution.resolve_customer(
                    dolibarr_reader,
                    gitea_reader,
                    name=customer_name,
                    email=customer_email,
                )
                if hint.status == entity_resolution.RESOLVED and hint.customer_code:
                    customer_code = hint.customer_code

            result = await self._call(state, "gitea.list_issues", {"state": "open", "limit": 50}, emit)
            candidates = _rows(result)
            filter_description = ""
            if customer_code:
                needle = f"{CUSTOMER_LABEL_PREFIX}{customer_code}".lower()
                candidates = [
                    row
                    for row in candidates
                    if needle in [str(label).lower() for label in row.get("labels") or []]
                ]
                filter_description = f"label {CUSTOMER_LABEL_PREFIX}{customer_code}"
            elif customer_name:
                needle = _norm(customer_name)
                candidates = [
                    row
                    for row in candidates
                    if needle in _norm(row.get("title")) or needle in _norm(row.get("body"))
                ]
                filter_description = f"customer name '{customer_name}'"
            else:
                # No issue reference and no customer identity: refuse to pick a
                # globally ranked issue that may belong to someone else.
                candidates = []
                filter_description = "no customer identity or issue reference"

            candidates.sort(key=lambda row: (_priority(row) == "high", str(row.get("updated_at", ""))), reverse=True)
            issue = candidates[0] if candidates else None
            if issue is None:
                state["limitations"].append(
                    f"No open Gitea issue matched {filter_description}; the investigation did not attach findings to an unrelated issue."
                )

        if not issue:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {"question": "Which support issue should be investigated?", "candidates": []}
            return
        state["issue"] = issue

        dolibarr_reader, gitea_reader = self._resolution_clients()
        resolution = entity_resolution.resolve_from_issue(dolibarr_reader, gitea_reader, issue)
        state["resolution"] = resolution.to_dict()
        await self._emit(state["investigation_id"], "entity.resolved", resolution.to_dict(), emit)

        orders: List[Dict[str, Any]] = []
        order_details: List[Dict[str, Any]] = []
        products: List[Dict[str, Any]] = []
        if resolution.customer_id:
            orders_result = await self._call(
                state,
                "dolibarr.list_sales_orders",
                {"customer_id": int(resolution.customer_id), "limit": 10},
                emit,
                required=False,
            )
            orders = _rows(orders_result)
            for order in orders[:5]:
                detail = await self._call(
                    state, "dolibarr.get_sales_order", {"order_id": int(order["id"])}, emit, required=False
                )
                if detail:
                    order_details.append(detail.data)
            products = await self._products_for_orders(state, order_details, emit)
        state["orders"] = orders

        correlations = self._correlate_customer(resolution, orders, [issue])
        state["correlations"] = correlations

        shortfalls = _shortfalls(order_details, products)
        issue_evidence = _evidence_for(state, "gitea.get_issue") or _evidence_for(state, "gitea.list_issues") or []

        state["findings"].append(
            _finding(
                "support",
                evidence_model.SOURCE_FACT,
                "HIGH" if _priority(issue) == "high" else "MEDIUM",
                f"Gitea issue #{issue.get('number')} is '{issue.get('state')}' with labels {', '.join(issue.get('labels') or []) or 'none'}.",
                issue_evidence,
                0.5,
                {"state": issue.get("state"), "priority": _priority(issue)},
            )
        )
        if orders:
            state["findings"].append(
                _finding(
                    "cross_system",
                    evidence_model.DERIVED,
                    "MEDIUM",
                    f"{len(orders)} Dolibarr sales order(s) belong to the customer linked to this issue via {resolution.method}.",
                    _evidence_for(state, "dolibarr.list_sales_orders") or [],
                    0.6,
                    {"orders": len(orders), "link_method": resolution.method},
                )
            )
        else:
            state["limitations"].append("No Dolibarr sales orders could be linked to this issue's customer.")
        if shortfalls:
            state["findings"].append(
                _finding(
                    "stock_pressure",
                    evidence_model.DERIVED,
                    "HIGH",
                    f"{len(shortfalls)} ordered line(s) exceed current stock on hand for this customer.",
                    _evidence_for(state, "dolibarr.get_product") or [],
                    0.65,
                    {"shortfall_lines": len(shortfalls)},
                )
            )

        state["recommendations"].append(
            {
                "recommendation_id": f"REC-{uuid.uuid4().hex[:6].upper()}",
                "summary": f"Add the investigation findings to Gitea issue #{issue.get('number')}.",
                "rationale": "The findings belong on the existing engineering issue so the responsible team has the cross-system context. This action posts a comment; it does not change priority, labels, assignee or issue state.",
                "risk": "LOW",
                "evidence_ids": issue_evidence,
            }
        )
        state["proposed_actions"].append(
            {
                "action_id": f"ACT-{uuid.uuid4().hex[:6].upper()}",
                "action_type": "gitea.comment_issue",
                "target_system": "gitea",
                "target_record": str(issue.get("number")),
                "parameters": {
                    "number": int(issue.get("number")),
                    "body": self._action_note(state, "Support investigation findings"),
                },
                "rationale": f"Issue #{issue.get('number')} is unresolved and connected to Dolibarr order records; add the evidence trail as a comment.",
                "requires_approval": True,
            }
        )
        state["headline"] = f"Support findings for issue #{issue.get('number')}"
        state["summary_facts"] = {
            "issue": issue.get("number"),
            "orders": len(orders),
            "shortfall_lines": len(shortfalls),
            "link_method": resolution.method,
        }

    # ---------------------------------------------------------- blast radius
    async def _blast_radius(
        self, state: Dict[str, Any], intent: IntentResult, emit: Emit
    ) -> None:
        """Deterministic business-to-engineering impact for one Gitea issue.

        The chain is explicit and evidence-backed:

        issue -> exact Dolibarr product reference -> open sales-order lines ->
        exposed customers, units, value and promised dates.

        A product is only linked when the issue contains the exact SKU as a
        token (or an explicit ``product:<SKU>`` label). Name similarity is never
        used, and an issue that names no product produces a stated gap instead
        of an invented impact chain.
        """
        entities = intent.entities
        issue_ref = entities.get("issue_ref")
        if not issue_ref:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {
                "question": "Which Gitea issue should the blast-radius analysis use?",
                "missing_information": ["issue number"],
            }
            return

        issue_result = await self._call(
            state, "gitea.get_issue", {"number": int(issue_ref)}, emit
        )
        if issue_result is None or not isinstance(issue_result.data, dict):
            state["limitations"].append(
                f"Issue #{issue_ref} could not be read, so no impact chain can be computed."
            )
            state["headline"] = f"Blast radius for issue #{issue_ref}"
            return
        issue = issue_result.data
        issue_evidence = _evidence_for(state, "gitea.get_issue")

        product_result = await self._call(
            state, "dolibarr.list_products", {"limit": 100}, emit
        )
        products = _rows(product_result)
        product_evidence = _evidence_for(state, "dolibarr.list_products")

        labels = [str(label) for label in issue.get("labels") or []]
        text = f"{issue.get('title') or ''}\n{issue.get('body') or ''}\n{' '.join(labels)}"
        matched_products: List[Dict[str, Any]] = []
        relationships: List[Dict[str, Any]] = []
        for product in products:
            ref = str(product.get("ref") or "").strip()
            if not ref:
                continue
            labelled = any(label.strip().lower() == f"product:{ref}".lower() for label in labels)
            mentioned = re.search(
                rf"(?<![A-Za-z0-9_-]){re.escape(ref)}(?![A-Za-z0-9_-])", text, re.IGNORECASE
            )
            if not (labelled or mentioned):
                continue
            method = (
                "gitea.issue_label+exact_product_ref"
                if labelled
                else "gitea.issue_text+exact_product_ref"
            )
            matched_products.append(product)
            relationships.append(
                {
                    "source_system": "gitea",
                    "source_object_type": "issue",
                    "source_record_id": str(issue.get("number")),
                    "target_system": "dolibarr",
                    "target_object_type": "product",
                    "target_record_id": str(product.get("id")),
                    "target_ref": ref,
                    "relationship_type": "affects",
                    "match_method": method,
                    "verification_status": "VERIFIED",
                    "evidence": f"Exact product reference {ref}",
                }
            )
            state["correlations"].append(
                {
                    "correlation_id": f"COR-{uuid.uuid4().hex[:6].upper()}",
                    "left_system": "dolibarr",
                    "left_record": str(product.get("id")),
                    "right_system": "gitea",
                    "right_record": str(issue.get("number")),
                    "method": method,
                    "classification": "verified",
                    "verified": True,
                    "confidence": 1.0,
                    "evidence": f"Exact product reference {ref}",
                }
            )

        state["blast_radius"] = {
            "issue": str(issue.get("number")),
            "issue_url": issue.get("url") or "",
            "priority": _priority(issue),
            "products": [
                {"product_id": str(p.get("id")), "ref": p.get("ref"), "label": p.get("label")}
                for p in matched_products
            ],
            "relationships": relationships,
            "affected_orders": [],
            "affected_customers": [],
            "exposed_units": 0.0,
            "exposed_value": 0.0,
            "formula": "",
            "score": 0.0,
        }

        if not matched_products:
            state["findings"].append(
                _finding(
                    "relationship_gap",
                    evidence_model.HYPOTHESIS,
                    "MEDIUM",
                    (
                        f"Issue #{issue.get('number')} names no exact Dolibarr product reference, "
                        "so no order impact can be attributed without an approved mapping."
                    ),
                    issue_evidence,
                    0.2,
                    {"matched_products": 0},
                )
            )
            state["limitations"].append(
                "No exact SKU was found in the issue. A name-based guess was refused; "
                "maintain an explicit product mapping to analyze this issue."
            )
            state["headline"] = f"Blast radius for issue #{issue.get('number')}"
            state["summary_facts"] = {
                "issue": issue.get("number"),
                "matched_products": 0,
                "affected_orders": 0,
                "affected_customers": 0,
            }
            return

        matched_ids = {str(p.get("id")) for p in matched_products}
        orders_result = await self._call(
            state, "dolibarr.list_sales_orders", {"limit": 100}, emit
        )
        orders = _rows(orders_result)
        open_orders = [
            order
            for order in orders
            if str(order.get("status") or "").upper() not in {"CLOSED", "CANCELED", "CANCELLED"}
        ]

        affected_orders: List[Dict[str, Any]] = []
        customers: Dict[str, str] = {}
        exposed_units = 0.0
        exposed_value = 0.0
        order_evidence = list(_evidence_for(state, "dolibarr.list_sales_orders"))
        for order in open_orders[:25]:
            lines = order.get("lines") or []
            detail = order
            if not lines:
                detail_result = await self._call(
                    state,
                    "dolibarr.get_sales_order",
                    {"order_id": order.get("id")},
                    emit,
                    required=False,
                )
                if detail_result is None or not isinstance(detail_result.data, dict):
                    continue
                detail = detail_result.data
                lines = detail.get("lines") or []
                order_evidence.extend(_evidence_for(state, "dolibarr.get_sales_order"))
            matched_lines = [
                line for line in lines if str(line.get("product_id")) in matched_ids
            ]
            if not matched_lines:
                continue
            line_units = sum(_num(line.get("qty")) for line in matched_lines)
            line_value = sum(
                _num(line.get("total_ht"))
                or _num(line.get("qty")) * _num(line.get("unit_price"))
                for line in matched_lines
            )
            exposed_units += line_units
            exposed_value += line_value
            customer_key = str(order.get("customer_id") or order.get("customer_name") or "")
            if customer_key:
                customers[customer_key] = str(order.get("customer_name") or customer_key)
            affected_orders.append(
                {
                    "order_id": str(order.get("id")),
                    "ref": order.get("ref"),
                    "customer_id": str(order.get("customer_id") or ""),
                    "customer_name": order.get("customer_name"),
                    "status": order.get("status"),
                    "delivery_date": order.get("delivery_date") or order.get("date"),
                    "exposed_units": round(line_units, 3),
                    "exposed_value": round(line_value, 2),
                    "products": [
                        {
                            "product_id": str(line.get("product_id")),
                            "ref": line.get("product_ref"),
                            "qty": _num(line.get("qty")),
                        }
                        for line in matched_lines
                    ],
                }
            )

        open_blocker = 1 if str(issue.get("state") or "").lower() == "open" else 0
        high_priority = 1 if _priority(issue) == "high" else 0
        score = round(
            min(
                1.0,
                0.40 * open_blocker
                + 0.30 * min(1.0, len(affected_orders) / 5.0)
                + 0.20 * min(1.0, exposed_value / 10000.0)
                + 0.10 * high_priority,
            ),
            3,
        )
        formula = (
            "min(1, 0.40*open_blocker + 0.30*min(1, affected_orders/5) + "
            "0.20*min(1, exposed_value/10000) + 0.10*high_priority)"
        )
        severity = "HIGH" if high_priority and affected_orders else ("MEDIUM" if affected_orders else "LOW")

        state["blast_radius"].update(
            {
                "affected_orders": affected_orders,
                "affected_customers": [
                    {"customer_id": customer_id, "name": name}
                    for customer_id, name in sorted(customers.items())
                ],
                "exposed_units": round(exposed_units, 3),
                "exposed_value": round(exposed_value, 2),
                "formula": formula,
                "score": score,
                "risk_breakdown": {
                    "open_blocker": open_blocker,
                    "affected_orders": len(affected_orders),
                    "exposed_value": round(exposed_value, 2),
                    "high_priority": high_priority,
                },
            }
        )

        state["findings"].append(
            _finding(
                "blast_radius",
                evidence_model.DERIVED,
                severity,
                (
                    f"Issue #{issue.get('number')} names {', '.join(sorted(str(p.get('ref')) for p in matched_products))}. "
                    f"{len(affected_orders)} open order(s) across {len(customers)} customer(s) contain those products, "
                    f"exposing {round(exposed_units, 3)} unit(s) and {round(exposed_value, 2)} in line value."
                ),
                issue_evidence + product_evidence + order_evidence,
                score,
                {
                    "formula": formula,
                    "open_blocker": open_blocker,
                    "affected_orders": len(affected_orders),
                    "affected_customers": len(customers),
                    "exposed_units": round(exposed_units, 3),
                    "exposed_value": round(exposed_value, 2),
                    "high_priority": high_priority,
                },
            )
        )
        state["headline"] = f"Blast radius for issue #{issue.get('number')}"
        state["summary_facts"] = {
            "issue": issue.get("number"),
            "matched_products": len(matched_products),
            "affected_orders": len(affected_orders),
            "affected_customers": len(customers),
            "exposed_units": round(exposed_units, 3),
            "exposed_value": round(exposed_value, 2),
        }

    # ------------------------------------------------------------------ helpers
    async def _products_for_orders(
        self, state: Dict[str, Any], order_details: List[Dict[str, Any]], emit: Emit
    ) -> List[Dict[str, Any]]:
        product_ids: List[int] = []
        for detail in order_details:
            for line in detail.get("lines") or []:
                product_id = line.get("product_id")
                if product_id and product_id not in product_ids:
                    product_ids.append(int(product_id))
        products: List[Dict[str, Any]] = []
        for product_id in product_ids[:8]:
            result = await self._call(
                state, "dolibarr.get_product", {"product_id": product_id}, emit, required=False
            )
            if result:
                products.append(result.data)
        return products

    async def _customer_issues(
        self,
        state: Dict[str, Any],
        resolution: entity_resolution.Resolution,
        emit: Emit,
    ) -> List[Dict[str, Any]]:
        if not self.gitea:
            return []
        code = resolution.customer_code
        if code:
            result = await self._call(
                state,
                "gitea.list_issues",
                {"state": "all", "label": f"{CUSTOMER_LABEL_PREFIX}{code}", "limit": 20},
                emit,
                required=False,
            )
            issues = _rows(result)
            if issues:
                return issues
        if not resolution.customer_name:
            return []
        result = await self._call(
            state, "gitea.list_issues", {"state": "all", "limit": 50}, emit, required=False
        )
        needle = _norm(resolution.customer_name)
        return [
            issue
            for issue in _rows(result)
            if needle in _norm(issue.get("title")) or needle in _norm(issue.get("body"))
        ]

    def _correlate_customer(
        self,
        resolution: entity_resolution.Resolution,
        orders: List[Dict[str, Any]],
        issues: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Build issue-to-customer correlations from relationship evidence only.

        ``resolution.confidence`` describes how sure we are about the Dolibarr
        customer; it says nothing about a particular Gitea issue. Each issue is
        therefore classified on its own evidence: an exact ``cust:<code>`` label
        or a Dolibarr order reference is verified, a plain customer-name mention
        is a candidate and must never be presented as verified.
        """
        correlations: List[Dict[str, Any]] = []
        order_refs = {str(o.get("ref")) for o in orders if o.get("ref")}
        code = resolution.customer_code
        name = resolution.customer_name
        for issue in issues:
            method = ""
            classification = ""
            verified = False
            confidence = 0.0
            evidence = ""
            labels = [str(label) for label in issue.get("labels") or []]
            text = f"{issue.get('title') or ''} {issue.get('body') or ''}"
            if code and f"{CUSTOMER_LABEL_PREFIX}{code}" in labels:
                method = "identity:gitea_label_customer_code"
                classification = "verified"
                verified = True
                confidence = 1.0
                evidence = f"Gitea issue carries label {CUSTOMER_LABEL_PREFIX}{code}"
            else:
                referenced = sorted(ref for ref in order_refs if ref and ref in text)
                if referenced:
                    method = "reference:dolibarr_order_ref_in_issue"
                    classification = "verified_reference"
                    verified = True
                    confidence = 0.9
                    evidence = f"Issue text references Dolibarr order {', '.join(referenced)}"
                elif name and _norm(name) in _norm(text):
                    method = "text:customer_name_mentioned"
                    classification = "candidate"
                    verified = False
                    confidence = 0.4
                    evidence = f"Issue text mentions the customer name '{name}'"
            if not method:
                continue
            correlations.append(
                {
                    "correlation_id": f"COR-{uuid.uuid4().hex[:6].upper()}",
                    "left_system": "dolibarr",
                    "left_record": resolution.customer_id or "",
                    "right_system": "gitea",
                    "right_record": str(issue.get("number")),
                    "method": method,
                    "classification": classification,
                    "verified": verified,
                    "confidence": confidence,
                    "evidence": evidence,
                }
            )
        return correlations

    async def _supplier_for_product(
        self,
        product_id: Any,
        *,
        state: Optional[Dict[str, Any]] = None,
        emit: Optional[Emit] = None,
    ) -> Optional[Dict[str, Any]]:
        if product_id in (None, ""):
            return None
        suppliers: List[Dict[str, Any]] = []
        capability_id = next(
            (
                candidate
                for candidate in (
                    "dolibarr.get_product_purchase_prices",
                    "dolibarr.supplier_prices",
                    "dolibarr.product_suppliers",
                )
                if self.registry.get(candidate)
            ),
            None,
        )
        if capability_id:
            if state is not None and emit is not None:
                result = await self._call(
                    state,
                    capability_id,
                    {"product_id": product_id},
                    emit,
                    required=False,
                )
                if result is None:
                    return None
            else:
                try:
                    result = await self.registry.invoke(capability_id, {"product_id": product_id})
                except CapabilityError:
                    return None
            rows = result.data
            if isinstance(rows, dict):
                rows = (
                    rows.get("purchase_prices")
                    or rows.get("supplier_prices")
                    or rows.get("prices")
                    or rows.get("data")
                    or []
                )
            suppliers = rows if isinstance(rows, list) else []
        elif self.read_mode == "strict_synapse":
            # No approved Synapse capability can answer this; stay truthful
            # instead of reaching the vendor database directly.
            return None
        else:
            try:
                suppliers = self.dolibarr.product_suppliers(product_id)
            except DolibarrError:
                return None
        valid = [s for s in suppliers if isinstance(s, dict) and s.get("supplier_id")]
        if not valid:
            return None
        priced = [s for s in valid if _num(s.get("buy_price")) > 0]
        if priced:
            return min(priced, key=lambda s: (_num(s.get("buy_price")), int(s["supplier_id"])))
        return valid[0]

    def _action_note(
        self,
        state: Dict[str, Any],
        prefix: str,
        closing: str = "Human approval was recorded before this comment was written.",
    ) -> str:
        facts = state.get("summary_facts") or {}
        evidence_ids = [e["evidence_id"] for e in state.get("evidence", [])][:8]
        lines = [f"{prefix} by Synapse Nexus."]
        if facts:
            lines.append("Findings: " + ", ".join(f"{k}={v}" for k, v in facts.items()))
        if evidence_ids:
            lines.append("Evidence: " + ", ".join(evidence_ids))
        lines.append(closing)
        return "\n".join(lines)

    # ---------------------------------------------------------------- finishing
    def _finish_clarification(
        self, inv_id: str, state: Dict[str, Any], intent: IntentResult, emit: Emit
    ) -> Dict[str, Any]:
        state["status"] = "NEEDS_CLARIFICATION"
        state.setdefault("clarification", {
            "question": "I need more information before investigating.",
            "missing_information": intent.missing_information,
        })
        result = self._build_result(state, intent, elapsed_ms=0.0)
        self._persist(inv_id, state, result)
        return result

    async def _adaptive_pass(
        self, state: Dict[str, Any], intent: IntentResult, emit: Emit
    ) -> None:
        """Fill evidence gaps with at most a bounded set of reviewed capabilities.

        The plan is built from evidence properties, not tool names, so it stays
        correct when a discovered capability replaces or supplements a fixed one.
        """
        plan = adaptive.build_plan(
            state, intent.intent, max_tool_calls=self.limits.max_tool_calls
        )
        gaps = plan["gaps"]
        plan["contradictions"] = adaptive.detect_contradictions(state.get("evidence") or [])
        if not gaps:
            state["plan"] = plan
            return

        used = [str(step.get("capability")) for step in state.get("steps", [])]
        followups = adaptive.select_followups(
            self.registry.descriptors(), gaps, used
        )
        plan["followups"] = followups
        state["plan"] = plan

        if not followups:
            return

        await self._emit(
            state["investigation_id"],
            "investigation.adaptive_plan",
            {"gaps": gaps, "followups": followups},
            emit,
        )

        # The follow-ups are independent reads, so invoke them together. Each
        # call reserves its own step sequence before awaiting, keeping the
        # recorded order stable while the network reads overlap.
        results = await asyncio.gather(
            *[
                self._call(
                    state,
                    item["capability"],
                    item["arguments"],
                    emit,
                    required=False,
                )
                for item in followups
            ]
        )

        for item, result in zip(followups, results):
            rows = _rows(result)
            evidence_ids = _evidence_for(state, item["capability"])
            state["findings"].append(
                _finding(
                    "adaptive_followup",
                    evidence_model.SOURCE_FACT,
                    "MEDIUM" if rows else "INFO",
                    (
                        f"Adaptive follow-up {item['capability']} answered the "
                        f"'{item['gap']}' evidence gap with {len(rows)} record(s)."
                    ),
                    evidence_ids,
                    0.6 if rows else 0.05,
                    {
                        "capability": item["capability"],
                        "gap": item["gap"],
                        "records": len(rows),
                    },
                )
            )
            if not rows:
                state["limitations"].append(
                    f"Adaptive follow-up {item['capability']} returned no records for the '{item['gap']}' gap."
                )

        plan["budget"]["used"] = int(state.get("tool_calls") or 0)
        plan["remaining_gaps"] = adaptive.detect_gaps(state, intent.intent)

    def _build_result(self, state: Dict[str, Any], intent: IntentResult, *, elapsed_ms: float) -> Dict[str, Any]:
        evidence = state.get("evidence", [])
        steps = state.get("steps", [])
        correlations = state.get("correlations", [])

        attempted = len(steps)
        succeeded = [s for s in steps if s.get("status") == "SUCCEEDED"]
        coverage = round(len(succeeded) / attempted, 3) if attempted else 0.0

        # Only evidence that was actually retrieved and carries a usable
        # freshness can support a confidence signal. UNKNOWN freshness is
        # reported separately and never counted as support.
        known_freshness = [
            e
            for e in evidence
            if e.get("retrieval_status") == evidence_model.CURRENT
            and e.get("freshness") == evidence_model.CURRENT
        ]
        unknown_freshness = [
            e
            for e in evidence
            if e.get("retrieval_status") == evidence_model.CURRENT
            and e.get("freshness") == evidence_model.UNKNOWN
        ]
        verified_correlations = [c for c in correlations if c.get("verified")]
        verified_ratio = (
            round(len(verified_correlations) / len(correlations), 3) if correlations else None
        )
        unresolved = len(state.get("limitations") or [])
        if state.get("status") == "NEEDS_CLARIFICATION":
            unresolved += 1

        freshness_ratio = (len(known_freshness) / len(evidence)) if evidence else 0.0
        if evidence:
            confidence = round(
                min(
                    0.95,
                    0.50 * coverage
                    + 0.30 * freshness_ratio
                    + 0.20 * (verified_ratio if verified_ratio is not None else 0.0),
                ),
                3,
            )
        else:
            confidence = 0.0

        status = state.get("status") or "COMPLETED"
        headline = state.get("headline") or intent.objective
        answer, narrative_source = self._compose_answer(state, intent, confidence)

        return {
            "investigation_id": state["investigation_id"],
            "query": state["query"],
            "actor": state["actor"],
            "intent": intent.intent,
            "capability_registry_version": state.get("capability_registry_version", getattr(self.registry, "version", 0)),
            "read_mode": self.read_mode,
            "intent_detail": intent.model_dump(),
            "status": status,
            "confidence": confidence,
            "confidence_meaning": (
                "Uncalibrated heuristic retained for compatibility: 50% evidence coverage + "
                "30% current-freshness evidence + 20% verified relationships. Evidence with "
                "UNKNOWN freshness never contributes. Read evidence_coverage, "
                "verified_relationships, freshness and unresolved_questions instead."
            ),
            "evidence_coverage": coverage,
            "verified_relationships": {
                "verified": len(verified_correlations),
                "total": len(correlations),
            },
            "freshness": {
                "current": len(known_freshness),
                "unknown": len(unknown_freshness),
                "unknown_sources": sorted(
                    {str(e.get("source_system") or e.get("integration_id")) for e in unknown_freshness}
                ),
            },
            "unresolved_questions": unresolved,
            "answer_reliability": {
                "status": "UNCALIBRATED",
                "note": "Not yet benchmarked against a known evaluation set.",
            },
            "headline": headline,
            "answer": answer,
            "narrative_source": narrative_source,
            "resolution": state.get("resolution"),
            "clarification": state.get("clarification"),
            "findings": state.get("findings", []),
            "correlations": state.get("correlations", []),
            "blast_radius": state.get("blast_radius"),
            "recommendations": state.get("recommendations", []),
            "proposed_actions": state.get("proposed_actions", []),
            "evidence": evidence,
            "steps": state.get("steps", []),
            "limitations": state.get("limitations", []),
            "discovered_capabilities": state.get("discovered_capabilities", []),
            "plan": state.get("plan"),
            "summary_facts": state.get("summary_facts", {}),
            "tool_calls": state.get("tool_calls", 0),
            "elapsed_ms": elapsed_ms,
            "created_at": state.get("started_at"),
            "model": {
                "enabled": bool(self.llm and self.llm.enabled),
                "provider": getattr(self.llm.config, "provider", "none") if self.llm else "none",
                "model": getattr(self.llm.config, "model", "") if self.llm else "",
            },
        }

    def _compose_answer(
        self, state: Dict[str, Any], intent: IntentResult, confidence: float
    ) -> tuple[str, str]:
        facts = state.get("summary_facts") or {}
        if state.get("status") == "NEEDS_CLARIFICATION":
            clarification = state.get("clarification") or {}
            candidates = clarification.get("candidates") or []
            text = clarification.get("question") or "I need more information."
            if candidates:
                text += "\n\nCandidates:\n" + "\n".join(
                    f"- {c.get('customer_name') or c.get('name')} ({c.get('customer_code') or c.get('dolibarr_customer_id') or c.get('id')})"
                    for c in candidates
                )
            return text, "deterministic"

        paragraphs: List[str] = []
        if facts:
            paragraphs.append(
                "Evidence summary: "
                + "; ".join(f"{key.replace('_', ' ')} = {value}" for key, value in facts.items())
                + "."
            )
        for finding in state.get("findings", []):
            ids = ", ".join(finding.get("evidence_ids") or []) or "no evidence"
            paragraphs.append(f"[{finding['fact_category']}] {finding['claim']} (evidence: {ids})")
        if state.get("recommendations"):
            paragraphs.append("Recommended next step: " + state["recommendations"][0]["summary"])
        if state.get("limitations"):
            paragraphs.append("Limitations: " + " ".join(state["limitations"][:4]))
        deterministic = "\n\n".join(paragraphs) or "No operational evidence was retrieved."

        narrative_source = "deterministic"
        if self.llm and self.llm.enabled and state.get("evidence"):
            evidence_ids = {e["evidence_id"] for e in state["evidence"]}
            narrative = self.llm.complete_json(
                system=(
                    "Write a concise operational briefing grounded only in the supplied evidence. "
                    "Do not invent numbers. Cite evidence ids inline like [EV-XXXX]. Return JSON with "
                    "fields 'summary' and 'cited_evidence_ids'."
                ),
                user=json.dumps(
                    {
                        "objective": intent.objective,
                        "facts": facts,
                        "findings": state.get("findings", []),
                        "limitations": state.get("limitations", []),
                        "available_evidence_ids": sorted(evidence_ids),
                    },
                    default=str,
                )[:20000],
                schema=Narrative,
                purpose="investigation_summary",
                investigation_id=state["investigation_id"],
            )
            if narrative and narrative.summary.strip() and set(narrative.cited_evidence_ids) <= evidence_ids:
                return narrative.summary.strip() + "\n\n" + deterministic, "model"
        return deterministic, narrative_source

    def _begin(self, inv_id: str, query: str, started_at: str) -> None:
        conn = get_conn()
        try:
            conn.execute(
                "INSERT INTO investigations "
                "(investigation_id, query, intent, headline, answer, status, confidence, data_json, limitations_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(investigation_id) DO UPDATE SET "
                "query=excluded.query, intent=excluded.intent, headline=excluded.headline, answer=excluded.answer, "
                "status=excluded.status, confidence=excluded.confidence, data_json=excluded.data_json, "
                "limitations_json=excluded.limitations_json",
                (
                    inv_id,
                    query,
                    "pending",
                    "Investigation running",
                    "",
                    "RUNNING",
                    0.0,
                    "{}",
                    "[]",
                    started_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _persist(self, inv_id: str, state: Dict[str, Any], result: Dict[str, Any]) -> None:
        conn = get_conn()
        conn.execute(
            "INSERT INTO investigations "
            "(investigation_id, query, intent, headline, answer, status, confidence, data_json, limitations_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(investigation_id) DO UPDATE SET "
            "query=excluded.query, intent=excluded.intent, headline=excluded.headline, answer=excluded.answer, "
            "status=excluded.status, confidence=excluded.confidence, data_json=excluded.data_json, "
            "limitations_json=excluded.limitations_json",
            (
                inv_id,
                state["query"],
                result["intent"],
                result["headline"],
                result["answer"],
                result["status"],
                result["confidence"],
                json.dumps(result, default=str),
                json.dumps(result.get("limitations", []), default=str),
                state.get("started_at") or utc_now(),
            ),
        )
        conn.execute("DELETE FROM findings WHERE investigation_id = ?", (inv_id,))
        for finding in result.get("findings", []):
            conn.execute(
                "INSERT OR REPLACE INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    finding["finding_id"],
                    inv_id,
                    finding["finding_type"],
                    finding["fact_category"],
                    finding["severity"],
                    finding["claim"],
                    finding["risk_score"],
                    json.dumps(finding.get("risk_breakdown", {}), default=str),
                ),
            )
        conn.commit()
        conn.close()
        self._persist_relationships(inv_id, result)

    def _persist_relationships(self, inv_id: str, result: Dict[str, Any]) -> None:
        """Record the explicit edges an investigation actually justified.

        Verified correlations and verified blast-radius links are the only rows
        written as VERIFIED. Name mentions remain PENDING candidates, which is
        what prevents a later reader from treating a suggestion as a fact.
        """
        for correlation in result.get("correlations") or []:
            left_system = str(correlation.get("left_system") or "dolibarr")
            right_system = str(correlation.get("right_system") or "gitea")
            if not (correlation.get("left_record") and correlation.get("right_record")):
                continue
            try:
                repository.upsert_relationship(
                    source_system=left_system,
                    source_object_type="customer" if left_system == "dolibarr" else "issue",
                    source_record_id=str(correlation["left_record"]),
                    target_system=right_system,
                    target_object_type="issue" if right_system == "gitea" else "customer",
                    target_record_id=str(correlation["right_record"]),
                    relationship_type="relates_to",
                    match_method=str(correlation.get("method") or "unknown"),
                    verification_status="VERIFIED" if correlation.get("verified") else "PENDING",
                    evidence=str(correlation.get("evidence") or ""),
                    investigation_id=inv_id,
                )
            except Exception:  # never fail a completed investigation on graph bookkeeping
                LOGGER.exception("Could not persist relationship for %s", inv_id)

        radius = result.get("blast_radius") or {}
        for relationship in radius.get("relationships") or []:
            try:
                repository.upsert_relationship(
                    source_system=str(relationship["source_system"]),
                    source_object_type=str(relationship["source_object_type"]),
                    source_record_id=str(relationship["source_record_id"]),
                    target_system=str(relationship["target_system"]),
                    target_object_type=str(relationship["target_object_type"]),
                    target_record_id=str(relationship["target_record_id"]),
                    relationship_type=str(relationship.get("relationship_type") or "relates_to"),
                    match_method=str(relationship.get("match_method") or ""),
                    verification_status="VERIFIED"
                    if str(relationship.get("verification_status")).upper() == "VERIFIED"
                    else "PENDING",
                    evidence=str(relationship.get("evidence") or ""),
                    investigation_id=inv_id,
                )
            except Exception:
                LOGGER.exception("Could not persist blast-radius relationship for %s", inv_id)


# --------------------------------------------------------------------- helpers
def _norm(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _priority(issue: Dict[str, Any]) -> str:
    labels = [str(label).lower() for label in issue.get("labels") or []]
    for level in ("high", "urgent", "normal", "low"):
        if any(level in label for label in labels):
            return "high" if level in {"high", "urgent"} else level
    return "normal"


def _shortfalls(
    order_details: List[Dict[str, Any]], products: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    by_id = {p.get("id"): p for p in products}
    rows: List[Dict[str, Any]] = []
    for detail in order_details:
        if str(detail.get("status")) in {"CLOSED", "CANCELED"}:
            continue
        for line in detail.get("lines") or []:
            product = by_id.get(line.get("product_id"))
            if not product:
                continue
            gap = _num(line.get("qty")) - _num(product.get("stock"))
            if gap > 0:
                rows.append(
                    {
                        "order_ref": detail.get("ref"),
                        "product_id": product.get("id"),
                        "product_ref": product.get("ref"),
                        "ordered": _num(line.get("qty")),
                        "stock": _num(product.get("stock")),
                        "gap": gap,
                    }
                )
    return rows


def _rows(result: Optional[ToolResult]) -> List[Dict[str, Any]]:
    if not result:
        return []
    data = result.data
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("data", "rows", "issues", "orders", "products"):
            value = data.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        return [data]
    return []


def _evidence_for(state: Dict[str, Any], capability_prefix: str) -> List[str]:
    return [
        e["evidence_id"]
        for e in state.get("evidence", [])
        if str(e.get("tool", "")).startswith(capability_prefix) and e.get("retrieval_status") == evidence_model.CURRENT
    ]


def _num(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _finding(
    finding_type: str,
    fact_category: str,
    severity: str,
    claim: str,
    evidence_ids: List[str],
    risk_score: float,
    risk_breakdown: Dict[str, Any],
) -> Dict[str, Any]:
    return {
        "finding_id": f"FND-{uuid.uuid4().hex[:8].upper()}",
        "finding_type": finding_type,
        "fact_category": fact_category,
        "severity": severity,
        "claim": claim,
        "evidence_ids": evidence_ids,
        "risk_score": round(float(risk_score), 3),
        "risk_breakdown": risk_breakdown,
    }
