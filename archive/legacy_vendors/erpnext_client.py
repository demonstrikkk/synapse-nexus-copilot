"""ERPNext / Frappe REST client.

Two credentials are supported by design:

* read credentials (``ERPNEXT_API_KEY`` / ``ERPNEXT_API_SECRET``) for discovery
  and investigation;
* a dedicated execution user (``ERPNEXT_WRITE_API_KEY`` / ``..._SECRET``) used
  only by the governed execution engine.

A client constructed with ``read_only=True`` refuses every mutating call before
the request is built, so a read-only MCP server cannot be tricked into writing.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

import httpx

from ..config import ERPNextConfig

JSONDict = Dict[str, Any]


class ERPNextError(RuntimeError):
    """Base class for ERPNext integration failures."""


class ERPNextUnavailable(ERPNextError):
    """Transport-level failure: DNS, timeout, connection refused."""


class ERPNextHTTPError(ERPNextError):
    def __init__(self, status_code: int, message: str, exc_type: str = "", payload: Any = None):
        super().__init__(f"ERPNext HTTP {status_code}: {message}")
        self.status_code = status_code
        self.exc_type = exc_type
        self.payload = payload


class ERPNextNotFound(ERPNextHTTPError):
    pass


class ERPNextWriteBlocked(ERPNextError):
    """Raised when a read-only client is asked to mutate a record."""


@dataclass(frozen=True)
class ERPNextPage:
    rows: List[JSONDict]
    total: Optional[int] = None


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), default=str)


def _clean_filters(filters: Optional[Sequence[Sequence[Any]]]) -> Optional[str]:
    if not filters:
        return None
    return _json([list(f) for f in filters])


def _message_from_payload(payload: Any) -> str:
    if isinstance(payload, dict):
        exc = payload.get("exception") or payload.get("message") or payload.get("_error_message")
        if exc:
            return str(exc)
        server_messages = payload.get("_server_messages")
        if server_messages:
            try:
                parsed = json.loads(server_messages)
                if isinstance(parsed, list) and parsed:
                    first = parsed[0]
                    if isinstance(first, str):
                        inner = json.loads(first)
                        return str(inner.get("message", first))
                    if isinstance(first, dict):
                        return str(first.get("message", first))
            except Exception:
                return str(server_messages)
    return str(payload)[:500]


class ERPNextClient:
    """Small, typed wrapper over the Frappe resource API."""

    def __init__(
        self,
        config: ERPNextConfig,
        *,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        read_only: bool = True,
        transport: Optional[httpx.BaseTransport] = None,
        retries: int = 1,
    ):
        if not config.base_url:
            raise ERPNextError("ERPNext base URL is not configured.")
        key = api_key if api_key is not None else config.api_key
        secret = api_secret if api_secret is not None else config.api_secret
        if not key or not secret:
            raise ERPNextError("ERPNext API key/secret are not configured.")
        self.base_url = config.base_url.rstrip("/")
        self.company = config.company
        self.page_size = max(1, min(config.page_size, 500))
        self.read_only = read_only
        self._timeout = config.timeout_seconds
        self._verify = config.verify_tls
        self._retries = max(0, retries)
        self._headers = {
            "Authorization": f"token {key}:{secret}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "synapse-nexus/2.0",
        }
        self._transport = transport

    # ------------------------------------------------------------------ core
    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers=self._headers,
            timeout=self._timeout,
            verify=self._verify,
            transport=self._transport,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[JSONDict] = None,
    ) -> Any:
        if method.upper() != "GET" and self.read_only:
            raise ERPNextWriteBlocked(
                f"Refusing {method.upper()} {path}: this client is read-only. "
                "Use the governed execution client with dedicated write credentials."
            )
        last_error: Optional[Exception] = None
        attempts = self._retries + 1 if method.upper() == "GET" else 1
        for attempt in range(attempts):
            started = time.perf_counter()
            try:
                with self._client() as client:
                    response = client.request(method, path, params=params, json=json_body)
                if response.status_code == 404:
                    raise ERPNextNotFound(404, _message_from_payload(_safe_json(response)), "")
                if response.status_code >= 400:
                    payload = _safe_json(response)
                    raise ERPNextHTTPError(
                        response.status_code,
                        _message_from_payload(payload),
                        str(payload.get("exc_type", "")) if isinstance(payload, dict) else "",
                        payload,
                    )
                return _safe_json(response)
            except ERPNextHTTPError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = ERPNextUnavailable(f"ERPNext transport error after {time.perf_counter() - started:.2f}s: {exc}")
                if attempt + 1 < attempts:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise last_error
        raise ERPNextUnavailable(str(last_error or "ERPNext request failed"))

    # ------------------------------------------------------------- resources
    def ping(self) -> JSONDict:
        return self._request("GET", "/api/method/ping")

    def whoami(self) -> JSONDict:
        data = self._request("GET", "/api/method/frappe.auth.get_logged_user")
        return {"user": data.get("message") if isinstance(data, dict) else data}

    def list_docs(
        self,
        doctype: str,
        *,
        fields: Optional[Sequence[str]] = None,
        filters: Optional[Sequence[Sequence[Any]]] = None,
        or_filters: Optional[Sequence[Sequence[Any]]] = None,
        order_by: str = "modified desc",
        limit: Optional[int] = None,
        limit_start: int = 0,
    ) -> List[JSONDict]:
        page_size = min(limit or self.page_size, self.page_size)
        params: Dict[str, Any] = {
            "limit_start": limit_start,
            "limit_page_length": page_size,
            "order_by": order_by,
        }
        if fields:
            params["fields"] = _json(list(fields))
        cleaned = _clean_filters(filters)
        if cleaned:
            params["filters"] = cleaned
        cleaned_or = _clean_filters(or_filters)
        if cleaned_or:
            params["or_filters"] = cleaned_or
        data = self._request("GET", f"/api/resource/{_quote(doctype)}", params=params)
        return list(data.get("data", []) if isinstance(data, dict) else [])

    def list_all(
        self,
        doctype: str,
        *,
        fields: Optional[Sequence[str]] = None,
        filters: Optional[Sequence[Sequence[Any]]] = None,
        or_filters: Optional[Sequence[Sequence[Any]]] = None,
        order_by: str = "modified desc",
        max_rows: int = 200,
    ) -> List[JSONDict]:
        rows: List[JSONDict] = []
        start = 0
        while len(rows) < max_rows:
            batch = self.list_docs(
                doctype,
                fields=fields,
                filters=filters,
                or_filters=or_filters,
                order_by=order_by,
                limit=min(self.page_size, max_rows - len(rows)),
                limit_start=start,
            )
            rows.extend(batch)
            if len(batch) < self.page_size:
                break
            start += len(batch)
        return rows[:max_rows]

    def get_doc(self, doctype: str, name: str) -> JSONDict:
        data = self._request("GET", f"/api/resource/{_quote(doctype)}/{_quote(name)}")
        if not isinstance(data, dict) or "data" not in data:
            raise ERPNextHTTPError(502, f"Unexpected ERPNext response for {doctype}/{name}", payload=data)
        return data["data"]

    def create_doc(self, doctype: str, values: JSONDict) -> JSONDict:
        data = self._request("POST", f"/api/resource/{_quote(doctype)}", json_body=values)
        return data.get("data", data) if isinstance(data, dict) else data

    def update_doc(self, doctype: str, name: str, values: JSONDict) -> JSONDict:
        data = self._request("PUT", f"/api/resource/{_quote(doctype)}/{_quote(name)}", json_body=values)
        return data.get("data", data) if isinstance(data, dict) else data

    # ------------------------------------------------------------- business
    def list_customers(self, search: Optional[str] = None, limit: int = 25) -> List[JSONDict]:
        fields = ["name", "customer_name", "customer_type", "customer_group", "territory", "email_id", "mobile_no", "modified"]
        if search:
            like = f"%{search}%"
            return self.list_docs(
                "Customer",
                fields=fields,
                or_filters=[["customer_name", "like", like], ["email_id", "like", like], ["name", "like", like]],
                limit=limit,
            )
        return self.list_docs("Customer", fields=fields, limit=limit)

    def get_customer(self, name: str) -> JSONDict:
        return self.get_doc("Customer", name)

    def list_sales_orders(
        self,
        *,
        customer: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 25,
    ) -> List[JSONDict]:
        fields = ["name", "customer", "customer_name", "transaction_date", "delivery_date", "status", "grand_total", "currency", "modified"]
        filters: List[List[Any]] = []
        if customer:
            filters.append(["customer", "=", customer])
        if status:
            filters.append(["status", "=", status])
        or_filters = None
        if search:
            like = f"%{search}%"
            or_filters = [["name", "like", like], ["customer_name", "like", like]]
        return self.list_docs(
            "Sales Order",
            fields=fields,
            filters=filters or None,
            or_filters=or_filters,
            order_by="transaction_date desc",
            limit=limit,
        )

    def get_sales_order(self, name: str) -> JSONDict:
        return self.get_doc("Sales Order", name)

    def list_delivery_notes(
        self,
        *,
        customer: Optional[str] = None,
        sales_order: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 25,
    ) -> List[JSONDict]:
        fields = ["name", "customer", "customer_name", "posting_date", "status", "modified"]
        filters: List[List[Any]] = []
        if customer:
            filters.append(["customer", "=", customer])
        if status:
            filters.append(["status", "=", status])
        rows = self.list_docs(
            "Delivery Note",
            fields=fields,
            filters=filters or None,
            order_by="posting_date desc",
            limit=limit,
        )
        if not sales_order:
            return rows
        # Delivery Note references the sales order in its child table. Filter
        # locally only for the small page we already fetched.
        matched: List[JSONDict] = []
        for row in rows:
            try:
                full = self.get_delivery_note(row["name"])
            except ERPNextError:
                continue
            refs = {item.get("against_sales_order") for item in full.get("items", [])}
            if sales_order in refs:
                matched.append(full)
        return matched

    def get_delivery_note(self, name: str) -> JSONDict:
        return self.get_doc("Delivery Note", name)

    def list_items(self, search: Optional[str] = None, limit: int = 50) -> List[JSONDict]:
        fields = ["name", "item_name", "item_group", "stock_uom", "is_stock_item", "reorder_levels", "modified"]
        if search:
            like = f"%{search}%"
            return self.list_docs(
                "Item",
                fields=fields,
                or_filters=[["item_name", "like", like], ["name", "like", like]],
                limit=limit,
            )
        return self.list_docs("Item", fields=fields, limit=limit)

    def get_item(self, name: str) -> JSONDict:
        return self.get_doc("Item", name)

    def list_bins(self, item_code: Optional[str] = None, warehouse: Optional[str] = None, limit: int = 50) -> List[JSONDict]:
        fields = ["name", "item_code", "warehouse", "actual_qty", "projected_qty", "reserved_qty", "ordered_qty", "valuation_rate", "modified"]
        filters: List[List[Any]] = []
        if item_code:
            filters.append(["item_code", "=", item_code])
        if warehouse:
            filters.append(["warehouse", "=", warehouse])
        rows = self.list_docs("Bin", fields=fields, filters=filters or None, limit=limit)
        # Frappe stores the reorder policy on the Item (`reorder_levels` child
        # table), not on Bin. Join it so callers get one stock row that carries
        # the threshold that applies to it.
        levels = self.reorder_levels_for([str(row.get("item_code") or "") for row in rows])
        for row in rows:
            row["reorder_level"] = _reorder_level_for(
                levels.get(str(row.get("item_code") or "")), row.get("warehouse")
            )
        return rows

    def reorder_levels_for(self, item_codes: Iterable[str]) -> Dict[str, List[JSONDict]]:
        """Read the Item Reorder child rows for a bounded set of item codes."""
        codes = [code for code in dict.fromkeys(item_codes) if code]
        if not codes:
            return {}
        rows = self.list_docs(
            "Item",
            fields=["name", "reorder_levels"],
            filters=[["name", "in", codes]],
            limit=len(codes),
        )
        return {str(row.get("name")): list(row.get("reorder_levels") or []) for row in rows}

    def list_purchase_orders(
        self,
        *,
        supplier: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 25,
    ) -> List[JSONDict]:
        fields = ["name", "supplier", "supplier_name", "transaction_date", "schedule_date", "status", "grand_total", "currency", "modified"]
        filters: List[List[Any]] = []
        if supplier:
            filters.append(["supplier", "=", supplier])
        if status:
            filters.append(["status", "=", status])
        return self.list_docs("Purchase Order", fields=fields, filters=filters or None, order_by="transaction_date desc", limit=limit)

    def get_purchase_order(self, name: str) -> JSONDict:
        return self.get_doc("Purchase Order", name)

    def list_suppliers(self, search: Optional[str] = None, limit: int = 25) -> List[JSONDict]:
        fields = ["name", "supplier_name", "supplier_group", "email_id", "modified"]
        if search:
            like = f"%{search}%"
            return self.list_docs(
                "Supplier",
                fields=fields,
                or_filters=[["supplier_name", "like", like], ["name", "like", like]],
                limit=limit,
            )
        return self.list_docs("Supplier", fields=fields, limit=limit)

    def create_purchase_order(
        self,
        *,
        supplier: str,
        items: Iterable[JSONDict],
        company: Optional[str] = None,
        schedule_date: Optional[str] = None,
        remarks: str = "",
    ) -> JSONDict:
        """Create a draft Purchase Order. Caller must be a write client."""
        item_rows = list(items)
        if not item_rows:
            raise ERPNextError("A purchase order needs at least one item.")
        payload: JSONDict = {
            "doctype": "Purchase Order",
            "supplier": supplier,
            "company": company or self.company,
            "docstatus": 0,
            "items": item_rows,
            "remarks": remarks or "Created by Synapse Nexus after approved investigation.",
        }
        if schedule_date:
            payload["schedule_date"] = schedule_date
        return self.create_doc("Purchase Order", payload)

    def count_docs(self, doctype: str) -> int:
        data = self._request(
            "GET",
            f"/api/resource/{_quote(doctype)}",
            params={"limit_page_length": 1, "fields": _json(["name"])},
        )
        # Frappe does not return a total by default; a count query is explicit.
        data = self._request(
            "GET",
            "/api/method/frappe.client.get_count",
            params={"doctype": doctype},
        )
        if isinstance(data, dict) and "message" in data:
            try:
                return int(data["message"])
            except (TypeError, ValueError):
                return 0
        return 0


def _reorder_level_for(levels: Optional[Sequence[JSONDict]], warehouse: Optional[str]) -> float:
    """Pick the reorder level that applies to a warehouse from Item Reorder rows.

    Rows without a warehouse are global and are honoured. When several rows
    apply, the highest threshold wins, which is the conservative choice for a
    replenishment recommendation.
    """
    applicable = [
        row
        for row in (levels or [])
        if not row.get("warehouse") or str(row.get("warehouse")) == str(warehouse or "")
    ]
    values = []
    for row in applicable:
        try:
            values.append(float(row.get("warehouse_reorder_level") or 0))
        except (TypeError, ValueError):
            continue
    return max(values) if values else 0.0


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"status_code": response.status_code, "text": response.text[:1000]}


def _quote(value: str) -> str:
    from urllib.parse import quote

    return quote(str(value), safe="")


def read_client_from_settings(config: ERPNextConfig, **kwargs: Any) -> ERPNextClient:
    return ERPNextClient(config, read_only=True, **kwargs)


def write_client_from_settings(config: ERPNextConfig, **kwargs: Any) -> ERPNextClient:
    if not config.write_api_key or not config.write_api_secret:
        raise ERPNextError("ERPNext write credentials are not configured.")
    if config.write_api_key == config.api_key:
        raise ERPNextError("ERPNext write credentials must be a dedicated user, separate from the read user.")
    return ERPNextClient(
        config,
        api_key=config.write_api_key,
        api_secret=config.write_api_secret,
        read_only=False,
        **kwargs,
    )
