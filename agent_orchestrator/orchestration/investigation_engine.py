"""Evidence-driven investigation engine.

Four reusable investigation capabilities run against live external records:

1. ``fulfilment_investigation`` — why is an order/customer fulfilment delayed?
2. ``inventory_procurement`` — what stock is at risk and what should be bought?
3. ``customer_360`` — consolidated Dolibarr + Gitea customer profile.
4. ``support_escalation`` — is a support issue connected to an order problem?

The engine is bounded (tool-call, step and time limits), emits durable events,
and produces findings that are explicitly classified as source facts, derived
calculations, hypotheses or recommendations. Nothing is fabricated: when a
source is unavailable the investigation records ``UNAVAILABLE`` evidence and a
limitation instead of inventing a value.
"""
from __future__ import annotations

import json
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
from .capabilities import CapabilityError, CapabilityRegistry, ToolResult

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
    ):
        from .capabilities import build_capabilities

        self.dolibarr = dolibarr
        self.gitea = gitea
        self.llm = llm
        self.semantic = semantic
        self.limits = limits or Limits()
        self.registry = registry or CapabilityRegistry(
            build_capabilities(dolibarr, gitea),
            timeout_seconds=min(25.0, self.limits.max_seconds),
            max_concurrent=self.limits.max_concurrent_calls,
        )

    # ------------------------------------------------------------------ public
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
        except Exception as exc:  # never lose the partial evidence trail
            state["limitations"].append(f"Investigation stopped early: {exc}")
            await self._emit(inv_id, "investigation.failed", {"error": str(exc)}, emit)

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
                observed={"error": str(exc)},
                provenance="direct_adapter",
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
                resolution = entity_resolution.resolve_customer(
                    self.dolibarr, self.gitea, customer_id=str(matched_order["customer_id"])
                )
                if resolution.customer:
                    resolution.notes.append(f"Resolved from sales order {matched_order.get('ref')}.")

        if resolution is None:
            resolution = entity_resolution.resolve_customer(
                self.dolibarr,
                self.gitea,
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
        for issue in open_issues[:3]:
            state["correlations"].append(
                {
                    "correlation_id": f"COR-{uuid.uuid4().hex[:6].upper()}",
                    "left_system": "dolibarr",
                    "left_record": customer_id,
                    "right_system": "gitea",
                    "right_record": str(issue.get("number")),
                    "method": resolution.method if resolution.confidence >= 0.95 else "reference:customer_name",
                    "verified": resolution.confidence >= 0.95,
                    "confidence": resolution.confidence,
                }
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
            supplier = self._supplier_for_product(shortfall["product_id"])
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
            supplier = self._supplier_for_product(row.get("id"))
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
            supplier = self._supplier_for_product(product_id)
            if supplier is None and suppliers:
                supplier = {
                    "supplier_id": suppliers[0].get("id"),
                    "supplier_name": suppliers[0].get("name"),
                    "buy_price": _num(top.get("price")),
                }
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
                    f"{product_ref} is below reorder level but no supplier is linked to the product or available in Dolibarr."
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
        resolution = entity_resolution.resolve_customer(
            self.dolibarr,
            self.gitea,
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
            result = await self._call(state, "gitea.list_issues", {"state": "open", "limit": 50}, emit)
            candidates = _rows(result)
            if entities.get("customer_code"):
                needle = f"{CUSTOMER_LABEL_PREFIX}{entities['customer_code']}".lower()
                candidates = [
                    row
                    for row in candidates
                    if needle in [str(label).lower() for label in row.get("labels") or []]
                ]
            candidates.sort(key=lambda row: (_priority(row) == "high", str(row.get("updated_at", ""))), reverse=True)
            issue = candidates[0] if candidates else None

        if not issue:
            state["status"] = "NEEDS_CLARIFICATION"
            state["clarification"] = {"question": "Which support issue should be investigated?", "candidates": []}
            return
        state["issue"] = issue

        resolution = entity_resolution.resolve_from_issue(self.dolibarr, self.gitea, issue)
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
                "summary": f"Post the cross-system context on Gitea issue #{issue.get('number')} and escalate to the high-priority queue.",
                "rationale": "Escalation keeps the issue visible to the responsible team while preserving the cross-system evidence.",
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
                    "body": self._action_note(state, "Support escalation investigation"),
                },
                "rationale": f"Issue #{issue.get('number')} is unresolved and connected to Dolibarr order records.",
                "requires_approval": True,
            }
        )
        state["headline"] = f"Support escalation: issue #{issue.get('number')}"
        state["summary_facts"] = {
            "issue": issue.get("number"),
            "orders": len(orders),
            "shortfall_lines": len(shortfalls),
            "link_method": resolution.method,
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
        correlations: List[Dict[str, Any]] = []
        order_refs = {str(o.get("ref")) for o in orders if o.get("ref")}
        code = resolution.customer_code
        for issue in issues:
            method = ""
            verified = False
            confidence = 0.0
            labels = [str(label) for label in issue.get("labels") or []]
            if code and f"{CUSTOMER_LABEL_PREFIX}{code}" in labels:
                method = "identity:gitea_label_customer_code"
                verified = True
                confidence = 1.0
            else:
                text = f"{issue.get('title') or ''} {issue.get('body') or ''}"
                referenced = [ref for ref in order_refs if ref and ref in text]
                if referenced:
                    method = "reference:dolibarr_order_ref_in_issue"
                    verified = True
                    confidence = 0.9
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
                    "verified": verified,
                    "confidence": confidence,
                }
            )
        return correlations

    def _supplier_for_product(self, product_id: Any) -> Optional[Dict[str, Any]]:
        if product_id in (None, ""):
            return None
        try:
            suppliers = self.dolibarr.product_suppliers(product_id)
        except DolibarrError:
            return None
        for supplier in suppliers:
            if supplier.get("supplier_id"):
                return supplier
        return None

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

    def _build_result(self, state: Dict[str, Any], intent: IntentResult, *, elapsed_ms: float) -> Dict[str, Any]:
        evidence = state.get("evidence", [])
        current = [
            e
            for e in evidence
            if e.get("retrieval_status") == evidence_model.CURRENT
            and e.get("freshness") in {evidence_model.CURRENT, evidence_model.UNKNOWN}
        ]
        verified_correlations = [c for c in state.get("correlations", []) if c.get("verified")]
        if evidence:
            confidence = round(min(0.95, 0.35 + 0.05 * len(current) + 0.1 * len(verified_correlations)), 3)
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
            "intent_detail": intent.model_dump(),
            "status": status,
            "confidence": confidence,
            "confidence_meaning": "0.35 baseline + 0.05 per current evidence record + 0.10 per verified cross-system correlation, capped at 0.95; 0.0 when no evidence was retrieved.",
            "headline": headline,
            "answer": answer,
            "narrative_source": narrative_source,
            "resolution": state.get("resolution"),
            "clarification": state.get("clarification"),
            "findings": state.get("findings", []),
            "correlations": state.get("correlations", []),
            "recommendations": state.get("recommendations", []),
            "proposed_actions": state.get("proposed_actions", []),
            "evidence": evidence,
            "steps": state.get("steps", []),
            "limitations": state.get("limitations", []),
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
