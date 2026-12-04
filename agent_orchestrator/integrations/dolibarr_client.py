"""Dolibarr REST client.

Dolibarr is a real ERP/CRM application (PHP + MySQL) with a documented REST API
at ``/api/index.php``. This module is the typed boundary the rest of Nexus uses.

Two credentials are supported by design:

* read credentials (``DOLIBARR_API_KEY``) for discovery and investigation;
* a dedicated execution user (``DOLIBARR_WRITE_API_KEY``) used only by the
  governed execution engine.

A client constructed with ``read_only=True`` refuses every mutating call before
the request is built, so a read-only adapter or MCP server cannot be tricked
into writing.

Records are normalised into stable, JSON-serialisable dictionaries. Dolibarr
returns epoch timestamps and sometimes string ids; both are converted here so
downstream code never has to guess.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

import httpx

from ..config import DolibarrConfig

JSONDict = Dict[str, Any]

# Dolibarr order status codes (llx_commande / llx_commande_fournisseur).
ORDER_STATUS = {
    -1: "CANCELED",
    0: "DRAFT",
    1: "VALIDATED",
    2: "APPROVED",
    3: "CLOSED",
}
SUPPLIER_ORDER_STATUS = {
    -1: "CANCELED",
    0: "DRAFT",
    1: "VALIDATED",
    2: "APPROVED",
    3: "CLOSED",
    4: "REFUSED",
}


class DolibarrError(RuntimeError):
    """Base class for Dolibarr integration failures."""


class DolibarrUnavailable(DolibarrError):
    """Transport-level failure: DNS, timeout, connection refused."""


class DolibarrHTTPError(DolibarrError):
    def __init__(self, status_code: int, message: str, endpoint: str = ""):
        super().__init__(f"{endpoint or 'Dolibarr'} -> HTTP {status_code}: {message}")
        self.status_code = status_code
        self.endpoint = endpoint


class DolibarrNotFound(DolibarrHTTPError):
    def __init__(self, status_code: int, message: str, endpoint: str = ""):
        super().__init__(status_code, message, endpoint)


class DolibarrWriteBlocked(DolibarrError):
    """Raised when a read-only client is asked to mutate state."""


def _iso(epoch: Any) -> Optional[str]:
    try:
        value = int(epoch)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return datetime.fromtimestamp(value, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _flag(value: Any) -> bool:
    return str(value).strip() in {"1", "true", "True"}


def normalise_thirdparty(row: JSONDict) -> JSONDict:
    # Dolibarr ``client`` is 0 (not a customer), 1 (customer), 2 (prospect),
    # 3 (customer and supplier). ``fournisseur`` is 0/1.
    client_code = _int(row.get("client")) or 0
    return {
        "id": _int(row.get("id")),
        "name": row.get("name") or "",
        "code": row.get("code_client") or row.get("code_fournisseur") or "",
        "code_client": row.get("code_client") or "",
        "code_fournisseur": row.get("code_fournisseur") or "",
        "email": row.get("email") or "",
        "town": row.get("town") or "",
        "is_customer": client_code in {1, 3},
        "is_supplier": _flag(row.get("fournisseur")),
        "updated_at": _iso(row.get("date_modification") or row.get("tms")),
    }


def normalise_product(row: JSONDict) -> JSONDict:
    return {
        "id": _int(row.get("id")),
        "ref": row.get("ref") or "",
        "label": row.get("label") or "",
        "price": _float(row.get("price")),
        "reorder_level": _float(row.get("seuil_stock_alerte")),
        "stock": _float(row.get("stock_reel")),
        "status": _int(row.get("status")),
        "buy_status": _int(row.get("status_buy")),
        "tobuy": _flag(row.get("tobuy")),
        "updated_at": _iso(row.get("date_modification") or row.get("tms")),
    }


def normalise_order_line(row: JSONDict) -> JSONDict:
    return {
        "id": _int(row.get("id")),
        "product_id": _int(row.get("fk_product")),
        "product_ref": row.get("product_ref") or "",
        "product_label": row.get("product_label") or "",
        "description": row.get("description") or "",
        "qty": _float(row.get("qty")),
        "unit_price": _float(row.get("subprice")),
        "total_ht": _float(row.get("total_ht")),
    }


class DolibarrClient:
    def __init__(
        self,
        config: DolibarrConfig,
        *,
        api_key: Optional[str] = None,
        read_only: bool = True,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.config = config
        self.read_only = read_only
        self.base_url = config.base_url.rstrip("/")
        self._api_key = api_key or config.api_key
        self._client = httpx.Client(
            base_url=self.base_url + "/api/index.php",
            headers={
                "DOLAPIKEY": self._api_key,
                "Accept": "application/json",
                # Dolibarr 24 can return an empty body with a gzip header on some
                # POST endpoints; asking for identity avoids a decoder error.
                "Accept-Encoding": "identity",
                "User-Agent": "synapse-nexus/4",
            },
            timeout=config.timeout_seconds,
            verify=config.verify_tls,
            transport=transport,
        )

    # ------------------------------------------------------------------ plumbing
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "DolibarrClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
    ) -> Any:
        if self.read_only and method.upper() not in {"GET", "HEAD"}:
            raise DolibarrWriteBlocked(
                f"Refusing {method} {path}: this client is read-only."
            )
        clean_params = {
            key: value
            for key, value in (params or {}).items()
            if value not in (None, "")
        }
        try:
            response = self._client.request(
                method.upper(), path, params=clean_params, json=json_body
            )
        except httpx.HTTPError as exc:
            raise DolibarrUnavailable(f"Dolibarr request failed: {exc}") from exc

        if response.status_code == 404:
            raise DolibarrNotFound(404, "record not found", f"{method} {path}")
        if response.status_code >= 400:
            detail = response.text[:400]
            raise DolibarrHTTPError(response.status_code, detail, f"{method} {path}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise DolibarrHTTPError(
                response.status_code, "response was not JSON", f"{method} {path}"
            ) from exc

    # -------------------------------------------------------------------- health
    def whoami(self) -> JSONDict:
        info = self._request("GET", "/users/info")
        if not isinstance(info, dict):
            return {"user": "unknown"}
        return {
            "user": info.get("login") or info.get("email") or "unknown",
            "id": _int(info.get("id")),
            "admin": _flag(info.get("admin")),
        }

    def ping(self) -> JSONDict:
        return self.whoami()

    # ---------------------------------------------------------------- customers
    def list_customers(self, search: Optional[str] = None, limit: int = 25) -> List[JSONDict]:
        rows = self._request("GET", "/thirdparties", params={"limit": limit, "sortfield": "t.nom", "sortorder": "ASC"})
        customers = [normalise_thirdparty(row) for row in rows or [] if isinstance(row, dict)]
        customers = [row for row in customers if row["is_customer"] or not row["is_supplier"]]
        if search:
            needle = search.strip().lower()
            customers = [
                row
                for row in customers
                if needle in row["name"].lower()
                or needle in str(row["id"])
                or needle in row["code"].lower()
                or needle in row["email"].lower()
            ]
        return customers[:limit]

    def get_customer(self, customer_id: Any) -> JSONDict:
        row = self._request("GET", f"/thirdparties/{int(customer_id)}")
        if not isinstance(row, dict):
            raise DolibarrNotFound(404, "customer not found", f"GET /thirdparties/{customer_id}")
        return normalise_thirdparty(row)

    def find_customer_by_code(self, code: str) -> Optional[JSONDict]:
        if not code:
            return None
        rows = self._request(
            "GET",
            "/thirdparties",
            params={"sqlfilters": f"(code_client:=:'{code}')", "limit": 1},
        )
        if isinstance(rows, list) and rows:
            return normalise_thirdparty(rows[0])
        return None

    def list_suppliers(self, search: Optional[str] = None, limit: int = 25) -> List[JSONDict]:
        rows = self._request(
            "GET",
            "/thirdparties",
            params={"limit": max(limit * 4, 50), "sortfield": "t.nom", "sortorder": "ASC"},
        )
        suppliers = [
            normalise_thirdparty(row)
            for row in rows or []
            if isinstance(row, dict) and _flag(row.get("fournisseur"))
        ]
        if search:
            needle = search.strip().lower()
            suppliers = [
                row
                for row in suppliers
                if needle in row["name"].lower()
                or needle in row["code"].lower()
                or needle in row["email"].lower()
            ]
        return suppliers[:limit]

    # ----------------------------------------------------------------- products
    def list_products(
        self, search: Optional[str] = None, limit: int = 50, include_stock: bool = True
    ) -> List[JSONDict]:
        params: Dict[str, Any] = {
            "limit": limit,
            "sortfield": "t.ref",
            "sortorder": "ASC",
        }
        if include_stock:
            params["includestockdata"] = 1
        rows = self._request("GET", "/products", params=params)
        products = [normalise_product(row) for row in rows or [] if isinstance(row, dict)]
        if search:
            needle = search.strip().lower()
            products = [
                row
                for row in products
                if needle in row["ref"].lower() or needle in row["label"].lower()
            ]
        return products[:limit]

    def get_product(self, product_id: Any, include_stock: bool = True) -> JSONDict:
        params = {"includestockdata": 1} if include_stock else None
        row = self._request("GET", f"/products/{int(product_id)}", params=params)
        if not isinstance(row, dict):
            raise DolibarrNotFound(404, "product not found", f"GET /products/{product_id}")
        return normalise_product(row)

    def find_product_by_ref(self, ref: str) -> Optional[JSONDict]:
        if not ref:
            return None
        try:
            row = self._request("GET", f"/products/ref/{ref}", params={"includestockdata": 1})
        except DolibarrNotFound:
            return None
        if isinstance(row, dict):
            return normalise_product(row)
        return None

    def product_suppliers(self, product_id: Any) -> List[JSONDict]:
        rows = self._request("GET", f"/products/{int(product_id)}/purchase_prices")
        suppliers: List[JSONDict] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            supplier_id = _int(row.get("fourn_id"))
            if not supplier_id:
                continue
            suppliers.append(
                {
                    "supplier_id": supplier_id,
                    "supplier_name": row.get("fourn_name") or "",
                    "buy_price": _float(row.get("fourn_price") or row.get("fourn_unitprice")),
                    "qty": _float(row.get("fourn_qty")),
                    "unit_price": _float(row.get("fourn_unitprice") or row.get("fourn_price")),
                    "ref_fourn": row.get("fourn_ref") or "",
                }
            )
        return suppliers

    # ------------------------------------------------------------- sales orders
    def list_sales_orders(
        self,
        customer_id: Any = None,
        status: Optional[str] = None,
        limit: int = 25,
    ) -> List[JSONDict]:
        params: Dict[str, Any] = {
            "limit": limit,
            "sortfield": "t.rowid",
            "sortorder": "DESC",
        }
        if customer_id not in (None, ""):
            params["thirdparty_ids"] = str(int(customer_id))
        rows = self._request("GET", "/orders", params=params)
        orders = [self._normalise_order(row) for row in rows or [] if isinstance(row, dict)]
        if status:
            wanted = status.strip().upper()
            orders = [order for order in orders if order["status"] == wanted]
        return orders[:limit]

    def get_sales_order(self, order_id: Any) -> JSONDict:
        row = self._request("GET", f"/orders/{int(order_id)}")
        if not isinstance(row, dict):
            raise DolibarrNotFound(404, "sales order not found", f"GET /orders/{order_id}")
        order = self._normalise_order(row)
        order["lines"] = self.get_order_lines(order["id"])
        return order

    def get_order_lines(self, order_id: Any) -> List[JSONDict]:
        rows = self._request("GET", f"/orders/{int(order_id)}/lines")
        return [normalise_order_line(row) for row in rows or [] if isinstance(row, dict)]

    def find_sales_order_by_ref(self, ref: str) -> Optional[JSONDict]:
        if not ref:
            return None
        try:
            row = self._request("GET", f"/orders/ref/{ref}")
        except DolibarrNotFound:
            return None
        if isinstance(row, dict):
            order = self._normalise_order(row)
            order["lines"] = self.get_order_lines(order["id"])
            return order
        return None

    def _normalise_order(self, row: JSONDict) -> JSONDict:
        code = _int(row.get("statut")) or 0
        return {
            "id": _int(row.get("id")),
            "ref": row.get("ref") or "",
            "customer_id": _int(row.get("socid")),
            "customer_name": row.get("thirdparty_name") or row.get("socname") or "",
            "status_code": code,
            "status": ORDER_STATUS.get(code, f"UNKNOWN({code})"),
            "total_ht": _float(row.get("total_ht")),
            "total_ttc": _float(row.get("total_ttc")),
            "date": _iso(row.get("date_commande") or row.get("datec")),
            "delivery_date": _iso(row.get("date_livraison")),
            "updated_at": _iso(row.get("date_modification") or row.get("tms")),
        }

    # ---------------------------------------------------------- supplier orders
    def list_supplier_orders(
        self, supplier_id: Any = None, limit: int = 25
    ) -> List[JSONDict]:
        params: Dict[str, Any] = {
            "limit": limit,
            "sortfield": "t.rowid",
            "sortorder": "DESC",
        }
        if supplier_id not in (None, ""):
            params["thirdparty_ids"] = str(int(supplier_id))
        rows = self._request("GET", "/supplierorders", params=params)
        return [
            self._normalise_supplier_order(row)
            for row in rows or []
            if isinstance(row, dict)
        ][:limit]

    def get_supplier_order(self, order_id: Any) -> JSONDict:
        row = self._request("GET", f"/supplierorders/{int(order_id)}")
        if not isinstance(row, dict):
            raise DolibarrNotFound(
                404, "supplier order not found", f"GET /supplierorders/{order_id}"
            )
        order = self._normalise_supplier_order(row)
        embedded = row.get("lines")
        if isinstance(embedded, list) and embedded:
            order["lines"] = [
                normalise_order_line(line) for line in embedded if isinstance(line, dict)
            ]
        else:
            # Dolibarr returns the lines inline on the order object. The separate
            # GET /supplierorders/{id}/lines route does not exist in 24.x, so a
            # re-fetch must never depend on it.
            order["lines"] = []
        return order

    def get_supplier_order_lines(self, order_id: Any) -> List[JSONDict]:
        order = self.get_supplier_order(order_id)
        return order.get("lines") or []

    def _normalise_supplier_order(self, row: JSONDict) -> JSONDict:
        code = _int(row.get("statut")) or 0
        return {
            "id": _int(row.get("id")),
            "ref": row.get("ref") or "",
            "supplier_id": _int(row.get("socid")),
            "supplier_name": row.get("thirdparty_name") or row.get("socname") or "",
            "status_code": code,
            "status": SUPPLIER_ORDER_STATUS.get(code, f"UNKNOWN({code})"),
            "total_ht": _float(row.get("total_ht")),
            "note": row.get("note_private") or row.get("note_public") or "",
            "date": _iso(row.get("date_commande") or row.get("datec")),
            "updated_at": _iso(row.get("date_modification") or row.get("tms")),
        }

    # --------------------------------------------------------------- mutations
    def create_supplier_order(
        self,
        supplier_id: int,
        lines: Iterable[JSONDict],
        note: str = "",
    ) -> JSONDict:
        """Create a *draft* supplier order with the given lines.

        Returns the freshly read order (including lines), never the write
        response alone: the caller verifies against the re-fetched record.
        """
        if self.read_only:
            raise DolibarrWriteBlocked("create_supplier_order requires write credentials.")
        body: Dict[str, Any] = {"socid": int(supplier_id), "ref": "auto"}
        if note:
            body["note_private"] = note
        created = self._request("POST", "/supplierorders", json_body=body)
        order_id = _int(created) if not isinstance(created, dict) else _int(created.get("id"))
        if not order_id:
            raise DolibarrHTTPError(502, f"unexpected create response: {created!r}", "POST /supplierorders")

        for line in lines:
            line_body: Dict[str, Any] = {
                "qty": _float(line.get("qty")),
                "subprice": _float(line.get("unit_price") or line.get("subprice")),
                "tva_tx": _float(line.get("vat_rate", 20)),
            }
            if line.get("product_id"):
                line_body["fk_product"] = int(line["product_id"])
            if line.get("description"):
                line_body["description"] = line["description"]
            self._request(
                "POST", f"/supplierorders/{order_id}/lines", json_body=line_body
            )
        return self.get_supplier_order(order_id)
