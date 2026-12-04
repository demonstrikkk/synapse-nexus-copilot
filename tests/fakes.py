"""In-memory stand-ins for Dolibarr and Gitea used by the v4 tests.

They implement the same method surface as the real clients so the investigation
and governance layers are exercised without network access. Every write records
state so postcondition verification is genuinely tested.

The seeded records mirror ``scripts/seed_vendors.py``: customers
``CU-APEX-001`` / ``CU-NORTH-002``, supplier ``SUP-MER-001``, products
``SKU-ROTOR-01`` (stock 12, reorder 50) and ``SKU-BEARING-02`` (stock 300,
reorder 120), one validated sales order, and two Gitea issues carrying
``cust:<code>`` labels.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from agent_orchestrator.integrations.dolibarr_client import (
    DolibarrNotFound,
    DolibarrWriteBlocked,
    ORDER_STATUS,
)
from agent_orchestrator.integrations.gitea_client import GiteaNotFound, GiteaWriteBlocked


def demo_store() -> Dict[str, Any]:
    return {
        "customers": [
            {
                "id": 2,
                "name": "Apex Components",
                "code": "CU-APEX-001",
                "code_client": "CU-APEX-001",
                "code_fournisseur": "",
                "email": "procurement@apex.example",
                "town": "Portland",
                "is_customer": True,
                "is_supplier": False,
                "updated_at": "2026-12-04T01:05:34Z",
            },
            {
                "id": 3,
                "name": "Northwind Traders",
                "code": "CU-NORTH-002",
                "code_client": "CU-NORTH-002",
                "code_fournisseur": "",
                "email": "buying@northwind.example",
                "town": "Seattle",
                "is_customer": True,
                "is_supplier": False,
                "updated_at": "2026-12-04T01:05:34Z",
            },
        ],
        "suppliers": [
            {
                "id": 4,
                "name": "Meridian Supply",
                "code": "SUP-MER-001",
                "code_client": "",
                "code_fournisseur": "SUP-MER-001",
                "email": "orders@meridian.example",
                "town": "Denver",
                "is_customer": False,
                "is_supplier": True,
                "updated_at": "2026-12-04T01:05:34Z",
            }
        ],
        "products": [
            {
                "id": 1,
                "ref": "SKU-ROTOR-01",
                "label": "Rotor Assembly",
                "price": 184.0,
                "reorder_level": 50.0,
                "stock": 12.0,
                "status": 1,
                "buy_status": 1,
                "tobuy": True,
                "updated_at": "2026-12-04T01:05:34Z",
            },
            {
                "id": 2,
                "ref": "SKU-BEARING-02",
                "label": "Precision Bearing",
                "price": 42.0,
                "reorder_level": 120.0,
                "stock": 300.0,
                "status": 1,
                "buy_status": 1,
                "tobuy": True,
                "updated_at": "2026-12-04T01:05:34Z",
            },
        ],
        "purchase_prices": {
            1: [{"supplier_id": 4, "supplier_name": "Meridian Supply", "buy_price": 118.0, "qty": 1.0, "unit_price": 118.0, "ref_fourn": "MER-1"}],
            2: [{"supplier_id": 4, "supplier_name": "Meridian Supply", "buy_price": 19.5, "qty": 1.0, "unit_price": 19.5, "ref_fourn": "MER-2"}],
        },
        "orders": [
            {
                "id": 1,
                "ref": "SO2612-0001",
                "customer_id": 2,
                "customer_name": "Apex Components",
                "status_code": 1,
                "status": "VALIDATED",
                "total_ht": 7200.0,
                "total_ttc": 8640.0,
                "date": "2026-12-03T19:35:34Z",
                "delivery_date": None,
                "updated_at": "2026-12-04T01:05:34Z",
                "lines": [
                    {"id": 1, "product_id": 1, "product_ref": "SKU-ROTOR-01", "product_label": "Rotor Assembly", "description": "", "qty": 30.0, "unit_price": 184.0, "total_ht": 5520.0},
                    {"id": 2, "product_id": 2, "product_ref": "SKU-BEARING-02", "product_label": "Precision Bearing", "description": "", "qty": 40.0, "unit_price": 42.0, "total_ht": 1680.0},
                ],
            }
        ],
        "supplier_orders": [],
        "issues": [
            {
                "number": 1,
                "title": "Apex Components - rotor order delayed",
                "body": "Customer reports that SO2612-0001 has not shipped.\n\nThey need 30 rotor assemblies for a production line restart.",
                "state": "open",
                "labels": ["cust:CU-APEX-001", "desk", "priority/high"],
                "author": "nexus-admin",
                "comments": 0,
                "created_at": "2026-12-04T00:42:34Z",
                "updated_at": "2026-12-04T00:42:34Z",
                "url": "",
            },
            {
                "number": 2,
                "title": "Northwind Traders - bearing tolerance question",
                "body": "Northwind asks whether SKU-BEARING-02 meets the tolerance spec for their line.",
                "state": "open",
                "labels": ["cust:CU-NORTH-002", "desk", "priority/normal"],
                "author": "nexus-admin",
                "comments": 0,
                "created_at": "2026-12-04T00:42:34Z",
                "updated_at": "2026-12-04T00:42:34Z",
                "url": "",
            },
        ],
        "comments": {1: [], 2: []},
        "labels": [
            {"id": 1, "name": "priority/high", "color": "c4736a", "description": "Needs same-day attention"},
            {"id": 2, "name": "priority/normal", "color": "b98f45", "description": "Normal queue"},
            {"id": 5, "name": "desk", "color": "877f70", "description": "Support desk"},
            {"id": 7, "name": "cust:CU-APEX-001", "color": "79b199", "description": "Apex Components customer identifier"},
            {"id": 8, "name": "cust:CU-NORTH-002", "color": "55907a", "description": "Northwind Traders customer identifier"},
        ],
    }


def _match(value: Any, needle: str) -> bool:
    return needle.lower() in str(value or "").lower()


class FakeDolibarr:
    def __init__(self, store: Dict[str, Any], read_only: bool = True):
        self.store = store
        self.read_only = read_only
        self.base_url = "http://dolibarr.test"
        self.page_size = 50

    # ------------------------------------------------------------------ reads
    def whoami(self) -> Dict[str, Any]:
        return {"user": "nexus-reader", "id": 2, "admin": False}

    def ping(self) -> Dict[str, Any]:
        return self.whoami()

    def list_customers(self, search: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        rows = list(self.store["customers"])
        if search:
            rows = [
                row
                for row in rows
                if _match(row.get("name"), search)
                or _match(row.get("code"), search)
                or _match(row.get("email"), search)
                or str(row.get("id")) == str(search)
            ]
        return copy.deepcopy(rows[:limit])

    def get_customer(self, customer_id: Any) -> Dict[str, Any]:
        for row in self.store["customers"] + self.store["suppliers"]:
            if str(row["id"]) == str(customer_id):
                return copy.deepcopy(row)
        raise DolibarrNotFound(404, f"Third party {customer_id} not found")

    def find_customer_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        if not code:
            return None
        for row in self.store["customers"]:
            if row.get("code") == code:
                return copy.deepcopy(row)
        return None

    def list_suppliers(self, search: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        rows = list(self.store["suppliers"])
        if search:
            rows = [row for row in rows if _match(row.get("name"), search) or _match(row.get("code"), search)]
        return copy.deepcopy(rows[:limit])

    def list_products(self, search: Optional[str] = None, limit: int = 50, include_stock: bool = True) -> List[Dict[str, Any]]:
        rows = list(self.store["products"])
        if search:
            rows = [row for row in rows if _match(row.get("ref"), search) or _match(row.get("label"), search)]
        return copy.deepcopy(rows[:limit])

    def get_product(self, product_id: Any, include_stock: bool = True) -> Dict[str, Any]:
        for row in self.store["products"]:
            if str(row["id"]) == str(product_id):
                return copy.deepcopy(row)
        raise DolibarrNotFound(404, f"Product {product_id} not found")

    def find_product_by_ref(self, ref: str) -> Optional[Dict[str, Any]]:
        for row in self.store["products"]:
            if row.get("ref") == ref:
                return copy.deepcopy(row)
        return None

    def product_suppliers(self, product_id: Any) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.store["purchase_prices"].get(int(product_id), []))

    def list_sales_orders(self, customer_id: Any = None, status: Optional[str] = None, limit: int = 25) -> List[Dict[str, Any]]:
        rows = list(self.store["orders"])
        if customer_id not in (None, ""):
            rows = [row for row in rows if str(row.get("customer_id")) == str(customer_id)]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        return copy.deepcopy(rows[:limit])

    def get_sales_order(self, order_id: Any) -> Dict[str, Any]:
        for row in self.store["orders"]:
            if str(row["id"]) == str(order_id):
                return copy.deepcopy(row)
        raise DolibarrNotFound(404, f"Sales order {order_id} not found")

    def get_order_lines(self, order_id: Any) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.get_sales_order(order_id).get("lines") or [])

    def find_sales_order_by_ref(self, ref: str) -> Optional[Dict[str, Any]]:
        for row in self.store["orders"]:
            if row.get("ref") == ref:
                return copy.deepcopy(row)
        return None

    def list_supplier_orders(self, supplier_id: Any = None, limit: int = 25) -> List[Dict[str, Any]]:
        rows = list(self.store["supplier_orders"])
        if supplier_id not in (None, ""):
            rows = [row for row in rows if str(row.get("supplier_id")) == str(supplier_id)]
        return copy.deepcopy(rows[:limit])

    def get_supplier_order(self, order_id: Any) -> Dict[str, Any]:
        for row in self.store["supplier_orders"]:
            if str(row["id"]) == str(order_id):
                return copy.deepcopy(row)
        raise DolibarrNotFound(404, f"Supplier order {order_id} not found")

    def get_supplier_order_lines(self, order_id: Any) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.get_supplier_order(order_id).get("lines") or [])

    # ----------------------------------------------------------------- writes
    def create_supplier_order(self, supplier_id: int, lines: List[Dict[str, Any]], note: str = "") -> Dict[str, Any]:
        if self.read_only:
            raise DolibarrWriteBlocked("read-only client")
        supplier = self.get_customer(supplier_id)
        if not supplier.get("is_supplier"):
            raise DolibarrWriteBlocked(f"Third party {supplier_id} is not a supplier")
        order_id = len(self.store["supplier_orders"]) + 1
        order = {
            "id": order_id,
            "ref": f"SO{2600 + order_id:04d}",
            "supplier_id": int(supplier_id),
            "supplier_name": supplier.get("name"),
            "status_code": 0,
            "status": ORDER_STATUS[0],
            "total_ht": sum(float(line.get("qty") or 0) * float(line.get("unit_price") or 0) for line in lines),
            "note": note,
            "date": "2026-12-04T02:00:00Z",
            "updated_at": "2026-12-04T02:00:00Z",
            "lines": [
                {
                    "id": index + 1,
                    "product_id": line.get("product_id"),
                    "product_ref": line.get("product_ref", ""),
                    "product_label": "",
                    "description": line.get("description", ""),
                    "qty": float(line.get("qty") or 0),
                    "unit_price": float(line.get("unit_price") or 0),
                    "total_ht": float(line.get("qty") or 0) * float(line.get("unit_price") or 0),
                }
                for index, line in enumerate(lines)
            ],
        }
        self.store["supplier_orders"].append(order)
        return copy.deepcopy(order)


class FakeGitea:
    def __init__(self, store: Dict[str, Any], read_only: bool = True):
        self.store = store
        self.read_only = read_only
        self.base_url = "http://gitea.test"
        self.owner = "nexus-admin"
        self.repo = "support"
        self.page_size = 50

    @property
    def repository_name(self) -> str:
        return f"{self.owner}/{self.repo}"

    def whoami(self) -> Dict[str, Any]:
        return {"user": "nexus-admin", "id": 1, "admin": True}

    def ping(self) -> Dict[str, Any]:
        return self.whoami()

    def repository(self) -> Dict[str, Any]:
        return {
            "owner": self.owner,
            "repo": self.repo,
            "full_name": self.repository_name,
            "open_issues": len([i for i in self.store["issues"] if i.get("state") == "open"]),
            "updated_at": "2026-12-04T00:42:34Z",
        }

    def list_issues(self, state: str = "open", label: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        rows = list(self.store["issues"])
        if state and state != "all":
            rows = [row for row in rows if row.get("state") == state]
        if label:
            wanted = {part.strip() for part in label.split(",") if part.strip()}
            rows = [row for row in rows if wanted.issubset(set(row.get("labels") or []))]
        return copy.deepcopy(rows[:limit])

    def get_issue(self, number: Any) -> Dict[str, Any]:
        for row in self.store["issues"]:
            if str(row["number"]) == str(number):
                return copy.deepcopy(row)
        raise GiteaNotFound(404, f"Issue {number} not found")

    def list_comments(self, number: Any) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.store["comments"].get(int(number), []))

    def list_labels(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.store["labels"])

    def create_comment(self, number: Any, body: str) -> Dict[str, Any]:
        if self.read_only:
            raise GiteaWriteBlocked("read-only client")
        if not body.strip():
            raise GiteaWriteBlocked("A comment body is required.")
        issue = self.get_issue(number)
        comments = self.store["comments"].setdefault(int(number), [])
        comment = {
            "id": len(comments) + 1,
            "body": body,
            "author": "nexus-admin",
            "created_at": "2026-12-04T02:00:00Z",
            "updated_at": "2026-12-04T02:00:00Z",
        }
        comments.append(comment)
        for row in self.store["issues"]:
            if str(row["number"]) == str(number):
                row["comments"] = len(comments)
                row["updated_at"] = "2026-12-04T02:00:00Z"
        return copy.deepcopy(comment)
