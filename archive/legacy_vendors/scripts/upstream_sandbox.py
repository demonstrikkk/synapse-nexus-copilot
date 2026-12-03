"""Strict sandbox that emulates the ERPNext (Frappe) and Zammad REST APIs.

This exists for one reason: to verify the Nexus integration path end to end when
no live ERPNext or Zammad instance is reachable. It is a conformance harness,
not a data source for the product.

It is deliberately unforgiving, so bugs that would only appear against a real
deployment surface here instead:

* credentials are required; a read credential is rejected for any write (403);
* unknown Frappe fields raise 417, exactly as Frappe does, so a ``fields`` list
  that would fail on a real instance fails here too;
* filters use Frappe semantics (``=``, ``like``, ``in``, comparisons, ``or_filters``);
* writes mutate the in-memory store, so postcondition verification re-reads a
  record that genuinely changed.

Run (two ports, two apps):

    uvicorn scripts.upstream_sandbox:frappe_app --port 8121
    uvicorn scripts.upstream_sandbox:zammad_app --port 8122
"""
from __future__ import annotations

import copy
import json
import os
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request

SEED_PATH = Path(__file__).resolve().parent / "fixtures" / "upstream_seed.json"

FRAPPE_FIELDS: Dict[str, set] = {
    "Customer": {"name", "customer_name", "customer_type", "customer_group", "territory", "email_id", "mobile_no", "modified"},
    "Sales Order": {
        "name", "customer", "customer_name", "transaction_date", "delivery_date", "status",
        "grand_total", "currency", "modified", "items", "docstatus", "company",
    },
    "Delivery Note": {"name", "customer", "customer_name", "posting_date", "status", "modified", "items", "docstatus"},
    "Item": {
        "name", "item_name", "item_group", "stock_uom", "is_stock_item", "standard_rate",
        "reorder_levels", "supplier_items", "modified",
    },
    "Bin": {
        "name", "item_code", "warehouse", "actual_qty", "projected_qty", "reserved_qty",
        "ordered_qty", "valuation_rate", "modified",
    },
    "Supplier": {"name", "supplier_name", "supplier_group", "email_id", "modified"},
    "Purchase Order": {
        "name", "supplier", "supplier_name", "transaction_date", "schedule_date", "status",
        "grand_total", "currency", "modified", "items", "docstatus", "company", "remarks",
    },
}


def _load_seed() -> Dict[str, Any]:
    return json.loads(SEED_PATH.read_text(encoding="utf-8"))


_SEED = _load_seed()

# ------------------------------------------------------------------ Frappe app
frappe_app = FastAPI(title="Frappe sandbox", version="0.1")
_FRAPPE_DB: Dict[str, List[Dict[str, Any]]] = copy.deepcopy(_SEED["frappe"])
_FRAPPE_LOCK = threading.Lock()


def _frappe_credentials() -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    read_key = os.environ.get("ERPNEXT_API_KEY", "")
    read_secret = os.environ.get("ERPNEXT_API_SECRET", "")
    write_key = os.environ.get("ERPNEXT_WRITE_API_KEY", "")
    write_secret = os.environ.get("ERPNEXT_WRITE_API_SECRET", "")
    if read_key and read_secret:
        mapping[f"{read_key}:{read_secret}"] = "read"
    if write_key and write_secret:
        mapping[f"{write_key}:{write_secret}"] = "write"
    return mapping


def _frappe_auth(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("token "):
        raise HTTPException(status_code=401, detail="Authentication required")
    role = _frappe_credentials().get(header[6:].strip())
    if role is None:
        raise HTTPException(status_code=401, detail="Invalid API key or secret")
    return role


def _require_write(role: str) -> None:
    if role != "write":
        raise HTTPException(
            status_code=403,
            detail={"exc_type": "PermissionError", "exception": "Read credentials may not modify records."},
        )


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _as_number(value: Any) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _like_regex(pattern: str) -> re.Pattern:
    escaped = re.escape(str(pattern))
    escaped = escaped.replace(r"\%", ".*").replace(r"\_", ".")
    return re.compile(f"^{escaped}$", re.IGNORECASE)


def _matches(row: Dict[str, Any], flt: Any) -> bool:
    if not isinstance(flt, (list, tuple)) or len(flt) < 3:
        return True
    field, op, value = str(flt[0]).split(".")[-1], str(flt[1]).lower(), flt[2]
    actual = row.get(field)
    if op in {"=", "=="}:
        if isinstance(value, (int, float)) or isinstance(actual, (int, float)):
            left, right = _as_number(actual), _as_number(value)
            if left is not None and right is not None:
                return left == right
        return str(actual) == str(value)
    if op == "!=":
        return str(actual) != str(value)
    if op == "like":
        return actual is not None and bool(_like_regex(str(value)).match(str(actual)))
    if op == "not like":
        return actual is None or not _like_regex(str(value)).match(str(actual))
    if op == "in":
        return str(actual) in {str(item) for item in (value or [])}
    if op == "not in":
        return str(actual) not in {str(item) for item in (value or [])}
    if op == "is":
        return (actual is None) if str(value).lower() == "not set" else (actual is not None)
    left, right = _as_number(actual), _as_number(value)
    if left is None or right is None:
        return False
    if op == ">":
        return left > right
    if op == "<":
        return left < right
    if op == ">=":
        return left >= right
    if op == "<=":
        return left <= right
    raise HTTPException(status_code=417, detail={"exc_type": "ValidationError", "exception": f"Unsupported operator '{op}'"})


def _validate_fields(doctype: str, fields: List[str]) -> None:
    known = FRAPPE_FIELDS.get(doctype)
    if known is None:
        return
    unknown = [field for field in fields if str(field).split(".")[-1] not in known]
    if unknown:
        raise HTTPException(
            status_code=417,
            detail={
                "exc_type": "ValidationError",
                "exception": f"Unknown column '{unknown[0]}' in field list for {doctype}",
            },
        )


def _json_param(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=417, detail={"exc_type": "ValidationError", "exception": f"Invalid JSON parameter: {exc}"}) from exc


@frappe_app.get("/__sandbox/health")
def frappe_health() -> Dict[str, Any]:
    return {"status": "ok", "doctypes": sorted(_FRAPPE_DB)}


@frappe_app.get("/api/method/ping")
def frappe_ping() -> Dict[str, str]:
    return {"message": "pong"}


@frappe_app.get("/api/method/frappe.auth.get_logged_user")
def frappe_logged_user(request: Request) -> Dict[str, str]:
    role = _frappe_auth(request)
    return {"message": f"nexus-{role}@sandbox.example"}


@frappe_app.get("/api/method/frappe.client.get_count")
def frappe_count(doctype: str, request: Request) -> Dict[str, int]:
    _frappe_auth(request)
    return {"message": len(_FRAPPE_DB.get(doctype, []))}


@frappe_app.get("/api/resource/{doctype}")
def frappe_list(doctype: str, request: Request) -> Dict[str, Any]:
    _frappe_auth(request)
    rows = _FRAPPE_DB.get(doctype)
    if rows is None:
        raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} not found"})
    params = request.query_params
    fields = _json_param(params.get("fields"), [])
    _validate_fields(doctype, fields)
    filters = _json_param(params.get("filters"), [])
    or_filters = _json_param(params.get("or_filters"), [])

    selected = [
        row
        for row in rows
        if (not filters or all(_matches(row, flt) for flt in filters))
        and (not or_filters or any(_matches(row, flt) for flt in or_filters))
    ]

    order_by = params.get("order_by") or "modified desc"
    for clause in reversed([c.strip() for c in order_by.split(",") if c.strip()]):
        parts = clause.split()
        field = parts[0].split(".")[-1]
        reverse = len(parts) > 1 and parts[1].lower() == "desc"
        selected.sort(key=lambda row: (row.get(field) is None, row.get(field)), reverse=reverse)

    try:
        start = int(params.get("limit_start") or 0)
        length = int(params.get("limit_page_length") or 20)
    except ValueError as exc:
        raise HTTPException(status_code=417, detail={"exc_type": "ValidationError", "exception": str(exc)}) from exc

    page = selected[start : start + max(0, length)]
    if fields:
        page = [{str(field).split(".")[-1]: row.get(str(field).split(".")[-1]) for field in fields} for row in page]
    return {"data": page}


@frappe_app.post("/api/resource/{doctype}")
async def frappe_create(doctype: str, request: Request) -> Dict[str, Any]:
    role = _frappe_auth(request)
    _require_write(role)
    rows = _FRAPPE_DB.get(doctype)
    if rows is None:
        raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} not found"})
    body = await request.json()

    with _FRAPPE_LOCK:
        doc = dict(body)
        doc.pop("doctype", None)
        if doctype == "Purchase Order":
            supplier = str(doc.get("supplier") or "")
            items = doc.get("items") or []
            if not supplier or not items:
                raise HTTPException(
                    status_code=417,
                    detail={"exc_type": "MandatoryError", "exception": "Supplier and at least one item are required."},
                )
            if not any(row.get("name") == supplier for row in _FRAPPE_DB["Supplier"]):
                raise HTTPException(
                    status_code=417,
                    detail={"exc_type": "LinkValidationError", "exception": f"Could not find Supplier: {supplier}"},
                )
            for item in items:
                code = item.get("item_code")
                item_doc = next((row for row in _FRAPPE_DB["Item"] if row.get("name") == code), None)
                if item_doc is None:
                    raise HTTPException(
                        status_code=417,
                        detail={"exc_type": "LinkValidationError", "exception": f"Could not find Item: {code}"},
                    )
                item.setdefault("rate", item_doc.get("standard_rate", 0))
                item.setdefault("amount", float(item.get("qty") or 0) * float(item.get("rate") or 0))
            doc.setdefault("name", f"PUR-ORD-2026-{len(rows) + 1:05d}")
            doc["supplier_name"] = next(row["supplier_name"] for row in _FRAPPE_DB["Supplier"] if row["name"] == supplier)
            doc["grand_total"] = sum(float(item.get("amount") or 0) for item in items)
            doc["currency"] = "USD"
            doc["company"] = doc.get("company") or "Apex Demo Co"
            doc["status"] = "Draft"
            doc["docstatus"] = 0
            doc.setdefault("transaction_date", date.today().isoformat())
        else:
            doc.setdefault("name", f"{doctype.replace(' ', '-').upper()}-{len(rows) + 1:05d}")
        doc["modified"] = _now()
        rows.append(doc)
    return {"data": doc}


@frappe_app.get("/api/resource/{doctype}/{name}")
def frappe_get(doctype: str, name: str, request: Request) -> Dict[str, Any]:
    _frappe_auth(request)
    rows = _FRAPPE_DB.get(doctype)
    if rows is None:
        raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} not found"})
    for row in rows:
        if row.get("name") == name:
            return {"data": row}
    raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} {name} not found"})


@frappe_app.put("/api/resource/{doctype}/{name}")
async def frappe_update(doctype: str, name: str, request: Request) -> Dict[str, Any]:
    role = _frappe_auth(request)
    _require_write(role)
    rows = _FRAPPE_DB.get(doctype)
    if rows is None:
        raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} not found"})
    body = await request.json()
    with _FRAPPE_LOCK:
        for row in rows:
            if row.get("name") == name:
                row.update({key: value for key, value in body.items() if key != "name"})
                row["modified"] = _now()
                return {"data": row}
    raise HTTPException(status_code=404, detail={"exc_type": "DoesNotExistError", "exception": f"{doctype} {name} not found"})


# ------------------------------------------------------------------ Zammad app
zammad_app = FastAPI(title="Zammad sandbox", version="0.1")
_ZAMMAD_DB: Dict[str, Any] = copy.deepcopy(_SEED["zammad"])
_ZAMMAD_LOCK = threading.Lock()


def _zammad_credentials() -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    read_token = os.environ.get("ZAMMAD_API_TOKEN", "")
    write_token = os.environ.get("ZAMMAD_WRITE_API_TOKEN", "")
    if read_token:
        mapping[read_token] = "read"
    if write_token:
        mapping[write_token] = "write"
    return mapping


def _zammad_auth(request: Request) -> str:
    header = request.headers.get("authorization", "")
    token = ""
    if header.lower().startswith("token "):
        raw = header[6:].strip()
        token = raw.split("=", 1)[1].strip().strip('"') if raw.lower().startswith("token=") else raw
    role = _zammad_credentials().get(token)
    if role is None:
        raise HTTPException(status_code=401, detail={"error": "Authentication required"})
    return role


def _ticket(ticket_id: int) -> Dict[str, Any]:
    for row in _ZAMMAD_DB["tickets"]:
        if int(row["id"]) == int(ticket_id):
            return row
    raise HTTPException(status_code=404, detail={"error": f"Ticket {ticket_id} not found"})


def _assets(ticket_ids: Optional[List[int]] = None) -> Dict[str, Dict[str, Any]]:
    wanted = None if ticket_ids is None else {int(item) for item in ticket_ids}
    return {
        "Ticket": {str(row["id"]): row for row in _ZAMMAD_DB["tickets"] if wanted is None or int(row["id"]) in wanted},
        "User": {str(row["id"]): row for row in _ZAMMAD_DB["users"]},
        "Organization": {str(row["id"]): row for row in _ZAMMAD_DB["organizations"]},
        "TicketState": {str(row["id"]): row for row in _ZAMMAD_DB["ticket_states"]},
        "TicketPriority": {str(row["id"]): row for row in _ZAMMAD_DB["ticket_priorities"]},
        "Group": {str(row["id"]): row for row in _ZAMMAD_DB["groups"]},
    }


@zammad_app.get("/__sandbox/health")
def zammad_health() -> Dict[str, Any]:
    return {"status": "ok", "tickets": len(_ZAMMAD_DB["tickets"])}


@zammad_app.get("/api/v1/users/me")
def zammad_me(request: Request) -> Dict[str, Any]:
    role = _zammad_auth(request)
    return {"id": 1, "login": f"nexus-{role}", "firstname": "Nexus", "lastname": role.title(), "email": f"nexus-{role}@sandbox.example"}


@zammad_app.get("/api/v1/tickets")
def zammad_tickets(request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    params = request.query_params
    page = max(1, int(params.get("page") or 1))
    per_page = max(1, min(int(params.get("per_page") or 25), 100))
    ordered = sorted(_ZAMMAD_DB["tickets"], key=lambda row: row.get("updated_at") or "", reverse=True)
    batch = ordered[(page - 1) * per_page : page * per_page]
    return {"tickets": batch, "assets": _assets([int(row["id"]) for row in batch])}


@zammad_app.get("/api/v1/tickets/search")
def zammad_search(request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    params = request.query_params
    query = str(params.get("query") or "").strip()
    limit = max(1, min(int(params.get("limit") or 25), 100))
    rows = list(_ZAMMAD_DB["tickets"])
    if ":" in query:
        field, _, value = query.partition(":")
        field = field.strip().lower()
        value = value.strip()
        if field in {"organization_id", "customer_id", "state_id", "priority_id", "group_id", "owner_id"}:
            rows = [row for row in rows if str(row.get(field)) == value]
        elif field == "number":
            rows = [row for row in rows if str(row.get("number")) == value]
        else:
            rows = []
    elif query:
        needle = query.lower()
        rows = [
            row
            for row in rows
            if needle in str(row.get("title", "")).lower() or needle in str(row.get("number", "")).lower()
        ]
    ids = [int(row["id"]) for row in rows[:limit]]
    return {"tickets": ids, "assets": _assets(ids)}


@zammad_app.get("/api/v1/tickets/{ticket_id}")
def zammad_ticket(ticket_id: int, request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    row = dict(_ticket(ticket_id))
    row["assets"] = _assets([ticket_id])
    return row


@zammad_app.put("/api/v1/tickets/{ticket_id}")
async def zammad_update(ticket_id: int, request: Request) -> Dict[str, Any]:
    role = _zammad_auth(request)
    if role != "write":
        raise HTTPException(status_code=403, detail={"error": "Read token may not modify tickets."})
    body = await request.json()
    with _ZAMMAD_LOCK:
        row = _ticket(ticket_id)
        for key in ("state_id", "priority_id", "group_id", "owner_id", "title"):
            if key in body and body[key] is not None:
                row[key] = body[key]
        article = body.get("article")
        if isinstance(article, dict) and article.get("body"):
            bucket = _ZAMMAD_DB["articles"].setdefault(str(ticket_id), [])
            bucket.append(
                {
                    "id": max([item["id"] for item in bucket] + [0]) + 1,
                    "ticket_id": int(ticket_id),
                    "body": article["body"],
                    "internal": bool(article.get("internal", True)),
                    "type": article.get("type", "note"),
                    "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                }
            )
        row["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        updated = dict(row)
        updated["assets"] = _assets([ticket_id])
    return updated


@zammad_app.get("/api/v1/ticket_articles/by_ticket/{ticket_id}")
def zammad_articles(ticket_id: int, request: Request) -> List[Dict[str, Any]]:
    _zammad_auth(request)
    _ticket(ticket_id)
    return list(_ZAMMAD_DB["articles"].get(str(ticket_id), []))


@zammad_app.get("/api/v1/ticket_states")
def zammad_states(request: Request) -> List[Dict[str, Any]]:
    _zammad_auth(request)
    return list(_ZAMMAD_DB["ticket_states"])


@zammad_app.get("/api/v1/ticket_priorities")
def zammad_priorities(request: Request) -> List[Dict[str, Any]]:
    _zammad_auth(request)
    return list(_ZAMMAD_DB["ticket_priorities"])


@zammad_app.get("/api/v1/groups")
def zammad_groups(request: Request) -> List[Dict[str, Any]]:
    _zammad_auth(request)
    return list(_ZAMMAD_DB["groups"])


@zammad_app.get("/api/v1/organizations/search")
def zammad_org_search(request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    query = str(request.query_params.get("query") or "").lower()
    limit = max(1, int(request.query_params.get("limit") or 10))
    rows = [row for row in _ZAMMAD_DB["organizations"] if query in str(row.get("name", "")).lower()]
    ids = [int(row["id"]) for row in rows[:limit]]
    return {"organizations": ids, "assets": _assets()}


@zammad_app.get("/api/v1/organizations/{organization_id}")
def zammad_org(organization_id: int, request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    for row in _ZAMMAD_DB["organizations"]:
        if int(row["id"]) == organization_id:
            return row
    raise HTTPException(status_code=404, detail={"error": "Organization not found"})


@zammad_app.get("/api/v1/users/search")
def zammad_user_search(request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    query = str(request.query_params.get("query") or "").lower()
    limit = max(1, int(request.query_params.get("limit") or 10))
    rows = [
        row
        for row in _ZAMMAD_DB["users"]
        if query in str(row.get("email", "")).lower() or query in str(row.get("login", "")).lower()
    ]
    ids = [int(row["id"]) for row in rows[:limit]]
    return {"users": ids, "assets": _assets()}


@zammad_app.get("/api/v1/users/{user_id}")
def zammad_user(user_id: int, request: Request) -> Dict[str, Any]:
    _zammad_auth(request)
    for row in _ZAMMAD_DB["users"]:
        if int(row["id"]) == user_id:
            return row
    raise HTTPException(status_code=404, detail={"error": "User not found"})
