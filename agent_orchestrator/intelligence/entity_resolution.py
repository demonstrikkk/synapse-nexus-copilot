"""Cross-system entity resolution.

Records are linked only through identifiers the source systems actually expose:

* the Dolibarr customer code (``code_client``) equals the value carried by a
  Gitea issue label of the form ``cust:<code>``;
* an explicit Dolibarr customer code quoted by the operator;
* an explicit Dolibarr customer id quoted by the operator.

Name similarity alone is never treated as a verified link. When more than one
record matches, the caller receives ``AMBIGUOUS`` with candidates and must ask
the operator.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..integrations.dolibarr_client import DolibarrClient, DolibarrError
from ..integrations.gitea_client import GiteaClient, GiteaError
from ..persistence import repository

RESOLVED = "RESOLVED"
AMBIGUOUS = "AMBIGUOUS"
NOT_FOUND = "NOT_FOUND"
PARTIAL = "PARTIAL"

CUSTOMER_LABEL_PREFIX = "cust:"


def _norm(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


@dataclass
class Resolution:
    status: str
    method: str = "none"
    confidence: float = 0.0
    customer: Optional[Dict[str, Any]] = None
    issues: List[Dict[str, Any]] = field(default_factory=list)
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    mapping_id: Optional[str] = None

    @property
    def customer_name(self) -> str:
        return str((self.customer or {}).get("name") or "")

    @property
    def customer_id(self) -> Optional[str]:
        value = (self.customer or {}).get("id")
        return str(value) if value not in (None, "") else None

    @property
    def customer_code(self) -> str:
        return str((self.customer or {}).get("code") or "")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "method": self.method,
            "confidence": self.confidence,
            "customer_name": self.customer_name,
            "dolibarr_customer_id": self.customer_id,
            "customer_code": self.customer_code,
            "dolibarr_customer": self.customer,
            "gitea_issue_numbers": [issue.get("number") for issue in self.issues],
            "gitea_issues": self.issues,
            "candidates": self.candidates,
            "notes": self.notes,
            "mapping_id": self.mapping_id,
        }


def _persist(resolution: Resolution, nexus_entity: str) -> None:
    if resolution.status not in {RESOLVED, PARTIAL}:
        return
    if not resolution.customer:
        return
    # ``resolution.confidence`` describes the Dolibarr customer match. It must
    # not be reused as evidence that a Gitea issue belongs to the customer.
    # When issues are linked, only an exact customer-code label verifies the
    # relationship; a title/body reference remains a candidate.
    issue_link_verified = (not resolution.issues) or ("label_code" in resolution.method)
    resolution.mapping_id = repository.upsert_entity_mapping(
        nexus_entity=nexus_entity,
        dolibarr_ref=resolution.customer_id,
        gitea_ref=",".join(str(i.get("number")) for i in resolution.issues) or None,
        method=resolution.method,
        confidence=resolution.confidence,
        verified=resolution.confidence >= 0.95 and issue_link_verified,
    )


def _candidate(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "dolibarr_customer_id": row.get("id"),
        "customer_name": row.get("name"),
        "customer_code": row.get("code"),
        "email": row.get("email"),
        "town": row.get("town"),
        "updated_at": row.get("updated_at"),
    }


def _label_customer_codes(issue: Dict[str, Any]) -> List[str]:
    codes: List[str] = []
    for label in issue.get("labels") or []:
        text = str(label)
        if text.startswith(CUSTOMER_LABEL_PREFIX):
            code = text[len(CUSTOMER_LABEL_PREFIX) :].strip()
            if code:
                codes.append(code)
    return codes


def link_issues(
    gitea: Optional[GiteaClient],
    customer: Dict[str, Any],
    *,
    notes: Optional[List[str]] = None,
) -> tuple[List[Dict[str, Any]], str, float]:
    """Find the support issues that belong to a Dolibarr customer.

    Returns ``(issues, method_suffix, confidence)``. A label match on the exact
    customer code is a verified identity link; a title/body mention is recorded
    as a weaker reference and never raises the confidence above 0.9.
    """
    notes = notes if notes is not None else []
    if gitea is None:
        return [], "", 0.0

    code = str(customer.get("code") or "").strip()
    name = str(customer.get("name") or "").strip()

    if code:
        try:
            labelled = gitea.list_issues(
                state="all", label=f"{CUSTOMER_LABEL_PREFIX}{code}", limit=50
            )
        except GiteaError as exc:
            notes.append(f"Gitea label lookup failed: {exc}")
            labelled = []
        if labelled:
            return labelled, "+gitea.label_code", 1.0

    if not name:
        return [], "", 0.0

    try:
        candidates = gitea.list_issues(state="all", limit=100)
    except GiteaError as exc:
        notes.append(f"Gitea issue listing failed: {exc}")
        return [], "", 0.0

    needle = _norm(name)
    code_needle = _norm(code)
    referenced = [
        issue
        for issue in candidates
        if needle in _norm(issue.get("title"))
        or needle in _norm(issue.get("body"))
        or (code_needle and code_needle in _norm(issue.get("title")))
        or (code_needle and code_needle in _norm(issue.get("body")))
    ]
    if referenced:
        return referenced, "+gitea.title_reference", 0.9
    return [], "", 0.0


def resolve_customer(
    dolibarr: DolibarrClient,
    gitea: Optional[GiteaClient],
    *,
    name: Optional[str] = None,
    email: Optional[str] = None,
    code: Optional[str] = None,
    customer_id: Optional[str] = None,
) -> Resolution:
    query = (code or name or email or customer_id or "").strip()
    if not query:
        return Resolution(
            status=NOT_FOUND,
            notes=["No customer name, email, code, or Dolibarr customer id was provided."],
        )

    notes: List[str] = []
    rows: List[Dict[str, Any]] = []

    if customer_id:
        try:
            rows = [dolibarr.get_customer(customer_id)]
        except DolibarrError as exc:
            return Resolution(
                status=NOT_FOUND,
                notes=[f"Dolibarr customer {customer_id} could not be read: {exc}"],
            )
    elif code:
        try:
            found = dolibarr.find_customer_by_code(code)
        except DolibarrError as exc:
            return Resolution(
                status=NOT_FOUND, notes=[f"Dolibarr customer code lookup failed: {exc}"]
            )
        rows = [found] if found else []
    else:
        try:
            rows = dolibarr.list_customers(search=query, limit=10)
        except DolibarrError as exc:
            return Resolution(
                status=NOT_FOUND, notes=[f"Dolibarr customer search failed: {exc}"]
            )

    exact = [
        row
        for row in rows
        if _norm(row.get("name")) == _norm(name or query)
        or _norm(row.get("code")) == _norm(code or query)
        or _norm(row.get("code_client")) == _norm(code or query)
        or (email and _norm(row.get("email")) == _norm(email))
        or str(row.get("id")) == str(customer_id or "")
    ]

    chosen: Optional[Dict[str, Any]] = None
    confidence = 0.0
    method = "none"
    status = NOT_FOUND

    if len(exact) == 1:
        chosen = exact[0]
        confidence = 1.0
        method = "dolibarr.exact_name_code_or_email"
        status = RESOLVED
    elif len(rows) == 1 and not exact:
        chosen = rows[0]
        confidence = 0.55
        method = "dolibarr.single_fuzzy_match"
        status = RESOLVED
        notes.append(
            "Only one Dolibarr customer matched the text; the match is not exact."
        )
    elif len(rows) > 1:
        return Resolution(
            status=AMBIGUOUS,
            method="dolibarr.multiple_matches",
            confidence=0.0,
            candidates=[_candidate(row) for row in rows[:10]],
            notes=[
                "Multiple Dolibarr customers matched. Confirm the intended customer before proceeding."
            ],
        )

    if not chosen:
        return Resolution(
            status=NOT_FOUND,
            method="dolibarr.no_match",
            notes=notes or ["No Dolibarr customer matched."],
        )

    issues, suffix, issue_confidence = link_issues(gitea, chosen, notes=notes)
    if issues:
        method = f"{method}{suffix}"
        confidence = max(confidence, issue_confidence)
    elif gitea is not None:
        notes.append("No Gitea issue carried this customer's identifier.")

    resolution = Resolution(
        status=status,
        method=method,
        confidence=confidence,
        customer=chosen,
        issues=issues,
        notes=notes,
    )
    _persist(resolution, nexus_entity=resolution.customer_name or query)
    return resolution


def resolve_from_issue(
    dolibarr: DolibarrClient,
    gitea: Optional[GiteaClient],
    issue: Dict[str, Any],
) -> Resolution:
    """Start from a Gitea issue and find the Dolibarr customer it belongs to."""
    notes: List[str] = []
    codes = _label_customer_codes(issue)

    for code in codes:
        try:
            customer = dolibarr.find_customer_by_code(code)
        except DolibarrError as exc:
            notes.append(f"Dolibarr customer code {code} lookup failed: {exc}")
            customer = None
        if customer:
            resolution = Resolution(
                status=RESOLVED,
                method="gitea.label_code+dolibarr.code",
                confidence=1.0,
                customer=customer,
                issues=[issue],
                notes=notes,
            )
            _persist(resolution, nexus_entity=resolution.customer_name)
            return resolution

    title = str(issue.get("title") or "")
    candidate_name = title.split(" - ", 1)[0].strip() if " - " in title else ""
    if candidate_name:
        resolution = resolve_customer(dolibarr, gitea, name=candidate_name)
        if resolution.status == RESOLVED and resolution.customer:
            resolution.method = f"gitea.title_customer_name+{resolution.method}"
            resolution.confidence = min(resolution.confidence, 0.9)
            if issue.get("number") not in {
                i.get("number") for i in resolution.issues
            }:
                resolution.issues.insert(0, issue)
            resolution.notes = notes + resolution.notes
            _persist(resolution, nexus_entity=resolution.customer_name)
            return resolution
        notes.extend(resolution.notes)

    return Resolution(
        status=PARTIAL,
        method="gitea.only",
        confidence=0.4,
        issues=[issue],
        notes=notes
        + [
            "No Dolibarr customer could be linked to this issue by customer label or exact name."
        ],
    )
