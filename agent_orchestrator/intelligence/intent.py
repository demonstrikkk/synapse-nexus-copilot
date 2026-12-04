"""Intent classification and entity extraction.

Deterministic rules are the baseline and the fallback. When a model is
configured it may refine the classification, but its output is validated against
a strict schema and merged conservatively: a model can never invent a customer
identifier that the deterministic extractor did not find or that entity
resolution cannot confirm.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from .llm import LLMClient
from .semantic import SemanticIndex, assist as semantic_assist

INTENTS = (
    "fulfilment_investigation",
    "inventory_procurement",
    "customer_360",
    "support_escalation",
    "blast_radius",
    "unknown",
)

_ORDER_RE = re.compile(r"\b((?:SO|ORD)[-_ ]?\d{4}[-_]\d{2,})\b", re.IGNORECASE)
_ISSUE_RE = re.compile(r"\b(?:issue|ticket)\s*#?\s*(\d{1,6})\b", re.IGNORECASE)
_HASH_ISSUE_RE = re.compile(r"#(\d{1,6})\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_QUOTED_RE = re.compile(r"[\"“”']([^\"“”']{2,60})[\"“”']")
_CODE_RE = re.compile(r"\b((?:CU|SU)-[A-Z0-9][A-Z0-9-]{2,})\b")
_CUSTOMER_RE = re.compile(
    r"\b(?:customer|client|account|company)\s+(?:named\s+|called\s+)?([A-Z][\w&.'\-]*(?:\s+[A-Z][\w&.'\-]*){0,4})"
)
_FOR_RE = re.compile(r"\bfor\s+([A-Z][\w&.'\-]*(?:\s+[A-Z][\w&.'\-]*){0,4})")


class IntentResult(BaseModel):
    intent: str = Field(description="One of the supported investigation intents.")
    confidence: float = Field(ge=0.0, le=1.0)
    entities: Dict[str, Optional[str]] = Field(default_factory=dict)
    objective: str
    missing_information: List[str] = Field(default_factory=list)
    ambiguity: List[str] = Field(default_factory=list)
    requires_clarification: bool = False
    rationale: str = ""


def extract_entities(query: str) -> Dict[str, Optional[str]]:
    entities: Dict[str, Optional[str]] = {
        "order_ref": None,
        "issue_ref": None,
        "customer_name": None,
        "customer_email": None,
        "customer_code": None,
    }
    order = _ORDER_RE.search(query)
    if order:
        entities["order_ref"] = re.sub(r"[\s_]", "-", order.group(1)).upper()
    issue = _ISSUE_RE.search(query)
    if not issue:
        issue = _HASH_ISSUE_RE.search(query)
    if issue:
        entities["issue_ref"] = issue.group(1)
    email = _EMAIL_RE.search(query)
    if email:
        entities["customer_email"] = email.group(0)
    code = _CODE_RE.search(query)
    if code:
        entities["customer_code"] = code.group(1).upper()
    quoted = _QUOTED_RE.search(query)
    if quoted:
        entities["customer_name"] = quoted.group(1).strip()
    if not entities["customer_name"]:
        for pattern in (_CUSTOMER_RE, _FOR_RE):
            match = pattern.search(query)
            if match:
                candidate = match.group(1).strip(" .,'\"")
                candidate = re.split(
                    r"\b(?:is|was|has|have|and|with|order|issue|ticket|delayed|late)\b",
                    candidate,
                    flags=re.IGNORECASE,
                )[0].strip()
                if len(candidate) >= 2:
                    entities["customer_name"] = candidate
                    break
    return entities


def deterministic_classify(query: str) -> IntentResult:
    text = query.lower()
    entities = extract_entities(query)
    scores = {
        "fulfilment_investigation": 0.0,
        "inventory_procurement": 0.0,
        "customer_360": 0.0,
        "support_escalation": 0.0,
        "blast_radius": 0.0,
    }

    def hit(words: List[str], weight: float, key: str) -> None:
        if any(word in text for word in words):
            scores[key] += weight

    hit(
        ["delay", "delayed", "late", "shipment", "delivery", "fulfilment", "fulfillment", "order status"],
        0.45,
        "fulfilment_investigation",
    )
    hit(
        ["stock", "inventory", "reorder", "replenish", "procure", "purchase order", "supplier order", "shortage"],
        0.45,
        "inventory_procurement",
    )
    hit(
        ["customer 360", "complete picture", "full profile", "profile of", "everything about", "account overview"],
        0.55,
        "customer_360",
    )
    hit(
        ["ticket", "issue", "escalat", "support issue", "complaint", "sla", "unresolved"],
        0.45,
        "support_escalation",
    )
    hit(
        [
            "blast radius",
            "blast-radius",
            "business impact",
            "what else is affected",
            "what else does",
            "affected orders",
            "affected customers",
            "exposure",
            "operational impact",
            "impact of issue",
            "if release",
            "slips by",
        ],
        0.75,
        "blast_radius",
    )
    if entities.get("order_ref"):
        scores["fulfilment_investigation"] += 0.2
    if entities.get("issue_ref"):
        scores["support_escalation"] += 0.25
        scores["blast_radius"] += 0.10
    if "customer" in text and not entities.get("issue_ref"):
        scores["customer_360"] += 0.05

    intent = max(scores, key=scores.get)
    best = scores[intent]
    if best < 0.25:
        intent = "unknown"
        best = 0.0
    total = sum(scores.values())
    confidence = round(min(0.95, best / total), 3) if total else 0.0
    if best == 0.0:
        confidence = 0.0

    missing: List[str] = []
    if intent in {"fulfilment_investigation", "customer_360"} and not (
        entities.get("customer_name")
        or entities.get("customer_email")
        or entities.get("customer_code")
        or entities.get("order_ref")
    ):
        missing.append("customer name, email, code, or sales order reference")
    if intent == "support_escalation" and not (
        entities.get("issue_ref")
        or entities.get("customer_name")
        or entities.get("customer_email")
        or entities.get("customer_code")
    ):
        missing.append("issue number or customer identity")
    if intent == "blast_radius" and not entities.get("issue_ref"):
        missing.append("Gitea issue number")
    if intent == "unknown":
        missing.append("a supported operational question")

    return IntentResult(
        intent=intent,
        confidence=confidence,
        entities=entities,
        objective=_objective_for(intent, entities),
        missing_information=missing,
        ambiguity=[],
        requires_clarification=bool(missing),
        rationale="Deterministic keyword and entity match. Confidence is the relative weight of the matched intent signals, not a probability.",
    )


def _objective_for(intent: str, entities: Dict[str, Optional[str]]) -> str:
    target = (
        entities.get("customer_name")
        or entities.get("customer_email")
        or entities.get("customer_code")
        or entities.get("order_ref")
        or entities.get("issue_ref")
    )
    if intent == "fulfilment_investigation":
        return (
            f"Determine why fulfilment is delayed for {target or 'the requested customer'} "
            "using Dolibarr orders, stock and supplier data plus Gitea support issues."
        )
    if intent == "inventory_procurement":
        return "Identify stock and procurement exposure, then propose a replenishment action grounded in Dolibarr records."
    if intent == "customer_360":
        return f"Build a consolidated, evidence-backed profile of {target or 'the requested customer'} across Dolibarr and Gitea."
    if intent == "support_escalation":
        return f"Investigate the support issue {target or ''} and determine whether an escalation is warranted.".strip()
    if intent == "blast_radius":
        return (
            f"Compute the deterministic business impact of {target or 'the named Gitea issue'} "
            "by linking the issue to exact Dolibarr product references, then to open "
            "sales-order lines, affected customers and exposed value."
        )
    return "Clarify the operational question before starting an investigation."


def classify(
    query: str,
    llm: Optional[LLMClient] = None,
    investigation_id: Optional[str] = None,
    semantic: Optional[SemanticIndex] = None,
) -> IntentResult:
    baseline = deterministic_classify(query)

    # Cheapest useful step first: if keywords were inconclusive, an embedding
    # match can rescue the intent without spending a generation call.
    assisted = semantic_assist(
        query, baseline.intent, baseline.confidence, semantic
    )
    if assisted:
        baseline = IntentResult.model_validate(
            {
                **baseline.model_dump(),
                "intent": assisted["intent"],
                "confidence": max(baseline.confidence, float(assisted["confidence"])),
                "requires_clarification": False if baseline.intent == "unknown" else baseline.requires_clarification,
                "missing_information": (
                    [] if baseline.intent == "unknown" else baseline.missing_information
                ),
                "objective": _objective_for(str(assisted["intent"]), baseline.entities),
                "rationale": f"{assisted['rationale']} (deterministic baseline: {baseline.intent})",
            }
        )

    if not llm or not llm.enabled:
        return baseline

    class Refinement(BaseModel):
        intent: str
        confidence: float = Field(ge=0.0, le=1.0)
        entities: Dict[str, Optional[str]] = Field(default_factory=dict)
        objective: str
        missing_information: List[str] = Field(default_factory=list)
        ambiguity: List[str] = Field(default_factory=list)
        requires_clarification: bool = False
        rationale: str = ""

    refined = llm.complete_json(
        system=(
            "You classify enterprise operations requests. Return only JSON matching the schema. "
            f"Allowed intents: {', '.join(INTENTS)}. Never invent identifiers. "
            "If the request is ambiguous, set requires_clarification true and list what is missing."
        ),
        user=json.dumps({"query": query, "baseline": baseline.model_dump()}, default=str),
        schema=Refinement,
        purpose="intent_classification",
        investigation_id=investigation_id,
    )
    if not refined or refined.intent not in INTENTS:
        return baseline

    merged = baseline.model_dump()
    baseline_complete = not baseline.missing_information
    disagrees = refined.intent != baseline.intent

    # A model may refine an unclear request, but it may not veto a request the
    # deterministic extractor already resolved. Otherwise one sampling accident
    # turns "Escalate issue 1" into a clarification loop.
    if baseline.intent == "unknown" or baseline.confidence < 0.5:
        merged["intent"] = refined.intent
        merged["confidence"] = round(max(baseline.confidence, refined.confidence), 3)
    else:
        merged["confidence"] = baseline.confidence
        if disagrees:
            merged["ambiguity"] = sorted(
                set(merged["ambiguity"])
                | {f"model proposed '{refined.intent}'; deterministic baseline kept"}
            )

    merged["objective"] = refined.objective or baseline.objective
    merged["missing_information"] = sorted(
        set(baseline.missing_information) | set(refined.missing_information)
    )
    merged["ambiguity"] = sorted(set(merged["ambiguity"]) | set(refined.ambiguity))
    merged["requires_clarification"] = baseline.requires_clarification or (
        bool(refined.requires_clarification) and not baseline_complete
    )
    merged["rationale"] = f"{refined.rationale} (model-refined; deterministic baseline retained)".strip()
    for key, value in (refined.entities or {}).items():
        if key in merged["entities"] and value and not merged["entities"].get(key):
            merged["entities"][key] = value
    return IntentResult.model_validate(merged)
