"""Bounded adaptive investigation planning.

The fixed workflows in ``investigation_engine`` remain the deterministic core.
This module adds a small, auditable layer around them:

* it states which evidence each intent needs;
* it detects which needs the workflow did not satisfy;
* it selects a bounded set of follow-up capabilities from the *actual* registry;
* it invokes those follow-ups in parallel (the engine enforces the budget);
* it flags contradictions between evidence rows instead of hiding them;
* it records the plan so the answer can be read against its gaps.

Nothing here invents a record or a number. Every decision is derived from the
intent, the registry descriptors and the evidence already collected.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .capabilities import known_capability_ids

CURRENT = "CURRENT"
MAX_FOLLOWUPS = 2


@dataclass(frozen=True)
class EvidenceNeed:
    key: str
    system: str
    description: str
    probe: str
    keywords: Tuple[str, ...] = ()
    required: bool = True


# The needs are deliberately expressed as evidence properties, not tool names.
# A workflow may satisfy a need with a direct capability, a discovered tool, or
# a later follow-up; the probe does not care which one produced the evidence.
NEEDS: Dict[str, Tuple[EvidenceNeed, ...]] = {
    "fulfilment_investigation": (
        EvidenceNeed("customer", "dolibarr", "resolved customer", "customer_resolved", ("customer", "thirdpart")),
        EvidenceNeed("orders", "dolibarr", "sales orders", "orders", ("order", "sales")),
        EvidenceNeed("stock", "dolibarr", "product and stock records", "products", ("product", "stock")),
        EvidenceNeed("support", "gitea", "linked issue evidence", "gitea_evidence", ("issue", "comment"), required=False),
    ),
    "inventory_procurement": (
        EvidenceNeed("stock", "dolibarr", "product and stock records", "products", ("product", "stock")),
        EvidenceNeed("suppliers", "dolibarr", "verified supplier relationship", "suppliers", ("supplier", "purchase")),
        EvidenceNeed("orders", "dolibarr", "open sales orders", "orders", ("order", "sales"), required=False),
        EvidenceNeed("risk_view", "dolibarr", "reviewed stock-risk capability", "risk_view", ("stock", "risk", "shortage", "reorder"), required=False),
    ),
    "customer_360": (
        EvidenceNeed("customer", "dolibarr", "resolved customer", "customer_resolved", ("customer", "thirdpart")),
        EvidenceNeed("orders", "dolibarr", "sales orders", "orders", ("order", "sales"), required=False),
        EvidenceNeed("support", "gitea", "linked issue evidence", "gitea_evidence", ("issue", "comment"), required=False),
    ),
    "support_escalation": (
        EvidenceNeed("issue", "gitea", "the named issue", "issue", ("issue",)),
        EvidenceNeed("comments", "gitea", "issue comments", "comments", ("comment",), required=False),
        EvidenceNeed("customer", "dolibarr", "linked customer or order", "customer_or_order", ("customer", "order", "thirdpart"), required=False),
    ),
    "blast_radius": (
        EvidenceNeed("issue", "gitea", "the named issue", "issue", ("issue",)),
        EvidenceNeed("products", "dolibarr", "exact product matches", "blast_products", ("product", "stock"), required=False),
        EvidenceNeed("orders", "dolibarr", "affected order lines", "affected_orders", ("order", "sales"), required=False),
    ),
}


def _current_evidence(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [row for row in state.get("evidence") or [] if row.get("retrieval_status") == CURRENT]


def _probe(name: str, state: Dict[str, Any], evidence: List[Dict[str, Any]]) -> bool:
    resolution = state.get("resolution") or {}
    if name == "customer_resolved":
        return bool(resolution.get("dolibarr_customer_id"))
    if name == "customer_or_order":
        return bool(resolution.get("dolibarr_customer_id")) or any(
            "order" in str(row.get("tool") or "").lower() for row in evidence
        )
    if name == "gitea_evidence":
        return any(row.get("source_system") == "gitea" for row in evidence)
    if name == "products":
        return bool(state.get("products")) or any(
            "product" in str(row.get("tool") or "").lower() for row in evidence
        )
    if name == "orders":
        return any("order" in str(row.get("tool") or "").lower() for row in evidence)
    if name == "suppliers":
        return bool(state.get("suppliers")) or any(
            "supplier" in str(row.get("tool") or "").lower() for row in evidence
        )
    if name == "risk_view":
        return bool(state.get("discovered_capabilities")) or any(
            "risk" in str(row.get("tool") or "").lower() for row in evidence
        )
    if name == "issue":
        return any(str(row.get("tool") or "") == "gitea.get_issue" for row in evidence)
    if name == "comments":
        return any("comment" in str(row.get("tool") or "").lower() for row in evidence)
    if name == "blast_products":
        return bool((state.get("blast_radius") or {}).get("products"))
    if name == "affected_orders":
        return bool((state.get("blast_radius") or {}).get("affected_orders"))
    return False


def detect_gaps(
    state: Dict[str, Any], intent: str
) -> List[Dict[str, Any]]:
    evidence = _current_evidence(state)
    gaps: List[Dict[str, Any]] = []
    for need in NEEDS.get(intent, ()):  # unknown intents simply have no plan
        if _probe(need.probe, state, evidence):
            continue
        gaps.append(
            {
                "key": need.key,
                "system": need.system,
                "description": need.description,
                "keywords": list(need.keywords),
                "required": need.required,
                "status": "MISSING",
            }
        )
    return gaps


def arguments_for(descriptor: Dict[str, Any]) -> Dict[str, Any]:
    properties = (descriptor.get("input_schema") or {}).get("properties") or {}
    arguments: Dict[str, Any] = {}
    if "limit" in properties:
        arguments["limit"] = 200
    return arguments


def select_followups(
    descriptors: Sequence[Dict[str, Any]],
    gaps: Sequence[Dict[str, Any]],
    used: Iterable[str],
    *,
    budget: int = MAX_FOLLOWUPS,
) -> List[Dict[str, Any]]:
    """Choose at most ``budget`` review-approved capabilities that fill a gap.

    Discovered capabilities are preferred. A known capability is eligible only
    when the gap is required, so the planner does not spend its budget re-reading
    broad lists for optional context.
    """
    used_ids = set(used)
    eligible = []
    for descriptor in descriptors:
        capability_id = str(descriptor.get("id") or "")
        if not capability_id or capability_id in used_ids or not descriptor.get("read_only", True):
            continue
        eligible.append(descriptor)

    selected: List[Dict[str, Any]] = []
    known = known_capability_ids()
    for gap in gaps:
        if len(selected) >= budget:
            break
        for descriptor in sorted(
            eligible,
            key=lambda item: (str(item.get("id")) in known, str(item.get("id"))),
        ):
            capability_id = str(descriptor.get("id"))
            if any(item["capability"] == capability_id for item in selected):
                continue
            haystack = " ".join(
                str(descriptor.get(key) or "") for key in ("id", "title", "description")
            ).lower()
            if not any(keyword in haystack for keyword in gap.get("keywords") or []):
                continue
            if not gap.get("required") and capability_id in known:
                continue
            selected.append(
                {
                    "capability": capability_id,
                    "gap": gap["key"],
                    "arguments": arguments_for(descriptor),
                    "discovered": capability_id not in known,
                }
            )
            break
    return selected


def _iter_rows(value: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item
    elif isinstance(value, dict):
        for key in ("data", "rows", "products", "issues", "orders"):
            rows = value.get(key)
            if isinstance(rows, list):
                for item in rows:
                    if isinstance(item, dict):
                        yield item
        if not any(isinstance(value.get(key), list) for key in ("data", "rows", "products", "issues", "orders")):
            yield value


def _observed_rows(evidence_row: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    observed = evidence_row.get("observed") or {}
    if isinstance(observed, dict) and "observed" in observed:
        observed = observed["observed"]
    return _iter_rows(observed)


def detect_contradictions(evidence: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Find the same identifier observed with conflicting values.

    The check is intentionally narrow: product stock and issue state. It reports
    a temporal inconsistency, not a verdict, because two reads can legitimately
    happen at different times.
    """
    product_observations: Dict[str, List[Dict[str, Any]]] = {}
    issue_states: Dict[str, List[Dict[str, Any]]] = {}

    for row in evidence:
        if row.get("retrieval_status") != CURRENT:
            continue
        tool = str(row.get("tool") or "")
        evidence_id = row.get("evidence_id")
        for observed in _observed_rows(row):
            ref = observed.get("ref") or observed.get("product_ref") or observed.get("sku")
            stock = observed.get("stock")
            if ref and isinstance(stock, (int, float)):
                product_observations.setdefault(str(ref), []).append(
                    {"value": float(stock), "tool": tool, "evidence_id": evidence_id}
                )
            number = observed.get("number")
            issue_state = observed.get("state")
            if number is not None and issue_state and "issue" in tool.lower():
                issue_states.setdefault(str(number), []).append(
                    {"value": str(issue_state), "tool": tool, "evidence_id": evidence_id}
                )

    conflicts: List[Dict[str, Any]] = []
    for ref, observations in product_observations.items():
        values = {round(item["value"], 4) for item in observations}
        if len(values) > 1:
            conflicts.append(
                {
                    "key": f"product:{ref}:stock",
                    "claim": (
                        f"Product {ref} was observed with different stock values "
                        f"({', '.join(sorted(str(v) for v in values))}); treat the reads as temporal, not a single truth."
                    ),
                    "evidence_ids": sorted({item["evidence_id"] for item in observations}),
                    "observations": observations,
                }
            )
    for number, observations in issue_states.items():
        values = {item["value"] for item in observations}
        if len(values) > 1:
            conflicts.append(
                {
                    "key": f"issue:{number}:state",
                    "claim": (
                        f"Issue #{number} was observed in different states "
                        f"({', '.join(sorted(values))}); verify which read is current."
                    ),
                    "evidence_ids": sorted({item["evidence_id"] for item in observations}),
                    "observations": observations,
                }
            )
    return conflicts


def build_plan(
    state: Dict[str, Any],
    intent: str,
    *,
    max_tool_calls: int,
    max_followups: int = MAX_FOLLOWUPS,
) -> Dict[str, Any]:
    return {
        "intent": intent,
        "needs": [
            {
                "key": need.key,
                "system": need.system,
                "description": need.description,
                "required": need.required,
            }
            for need in NEEDS.get(intent, ())
        ],
        "gaps": detect_gaps(state, intent),
        "followups": [],
        "contradictions": [],
        "budget": {
            "max_tool_calls": max_tool_calls,
            "max_followups": max_followups,
            "used": int(state.get("tool_calls") or 0),
        },
    }
