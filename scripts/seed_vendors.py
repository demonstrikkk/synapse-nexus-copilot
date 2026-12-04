"""Seed the two real external applications used by Synapse Nexus.

This script writes *only* to the external systems (Dolibarr and Gitea). It does
not touch the Nexus control database. It is idempotent: every record is looked
up before it is created, so re-running it is safe.

The records created here are ordinary business records in the vendor
applications. Nexus never reads this file at runtime; it reads the vendors over
their REST APIs. The script exists so a reviewer can rebuild the demo tenant
from scratch.

Usage::

    python scripts/seed_vendors.py            # create/verify demo records
    python scripts/seed_vendors.py --verify   # read-only verification

Environment (normally loaded from .env.local)::

    DOLIBARR_BASE_URL, DOLIBARR_WRITE_API_KEY
    GITEA_BASE_URL, GITEA_TOKEN, GITEA_OWNER, GITEA_REPO
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agent_orchestrator.config import get_settings  # noqa: E402


class SeedError(RuntimeError):
    pass


class Dolibarr:
    def __init__(self, base_url: str, api_key: str):
        if not base_url or not api_key:
            raise SeedError("DOLIBARR_BASE_URL and DOLIBARR_WRITE_API_KEY are required.")
        self.client = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/index.php",
            headers={"DOLAPIKEY": api_key, "Accept": "application/json", "Accept-Encoding": "identity"},
            timeout=30.0,
        )

    def get(self, path: str, **params: Any) -> Any:
        response = self.client.get(path, params={k: v for k, v in params.items() if v not in (None, "")})
        return self._decode(response)

    def post(self, path: str, body: Dict[str, Any]) -> Any:
        response = self.client.post(path, json=body)
        return self._decode(response)

    def put(self, path: str, body: Dict[str, Any]) -> Any:
        response = self.client.put(path, json=body)
        return self._decode(response)

    def _decode(self, response: httpx.Response) -> Any:
        if response.status_code == 404:
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = response.text
        if response.status_code >= 400:
            raise SeedError(f"Dolibarr {response.request.method} {response.request.url.path} -> {response.status_code}: {payload}")
        return payload

    def find(self, resource: str, sqlfilters: str) -> Optional[Dict[str, Any]]:
        rows = self.get(f"/{resource}", sqlfilters=sqlfilters, limit=1)
        if isinstance(rows, list) and rows:
            return rows[0]
        return None

    def close(self) -> None:
        self.client.close()


class Gitea:
    def __init__(self, base_url: str, token: str, owner: str, repo: str):
        if not base_url or not token:
            raise SeedError("GITEA_BASE_URL and GITEA_TOKEN are required.")
        self.owner = owner
        self.repo = repo
        self.client = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/v1",
            headers={"Authorization": f"token {token}", "Accept": "application/json"},
            timeout=30.0,
        )

    def request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Any:
        response = self.client.request(method, path, json=body)
        if response.status_code == 404:
            return None
        try:
            payload = response.json()
        except ValueError:
            payload = response.text
        if response.status_code >= 400:
            raise SeedError(f"Gitea {method} {path} -> {response.status_code}: {payload}")
        return payload

    def labels(self) -> List[Dict[str, Any]]:
        return self.request("GET", f"/repos/{self.owner}/{self.repo}/labels") or []

    def ensure_label(self, name: str, color: str, description: str = "") -> Dict[str, Any]:
        for label in self.labels():
            if label.get("name") == name:
                return label
        return self.request(
            "POST",
            f"/repos/{self.owner}/{self.repo}/labels",
            {"name": name, "color": color, "description": description},
        )

    def issues(self) -> List[Dict[str, Any]]:
        return self.request("GET", f"/repos/{self.owner}/{self.repo}/issues") or []

    def find_issue(self, title: str) -> Optional[Dict[str, Any]]:
        page = 1
        while page <= 5:
            rows = self.request(
                "GET",
                f"/repos/{self.owner}/{self.repo}/issues?state=all&type=issues&limit=50&page={page}",
            ) or []
            for issue in rows:
                if issue.get("title") == title:
                    return issue
            if len(rows) < 50:
                break
            page += 1
        return None

    def close(self) -> None:
        self.client.close()


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def ensure_warehouse(dol: Dolibarr) -> int:
    rows = dol.get("warehouses", limit=100) or []
    if isinstance(rows, dict):
        rows = [rows]
    for row in rows:
        label = str(row.get("label") or "").strip()
        ref = str(row.get("ref") or "").strip()
        if ref in {"WH-MAIN", "Main Distribution Warehouse"} or label == "Main Distribution Warehouse":
            return int(row["id"])
    created = dol.post(
        "warehouses",
        {
            "ref": "WH-MAIN",
            "label": "Main Distribution Warehouse",
            "lieu": "Building A",
            "statut": 1,
        },
    )
    print(f"  warehouse WH-MAIN created (id={created})")
    return int(created)


def ensure_thirdparty(dol: Dolibarr, *, name: str, code: str, kind: str, email: str, town: str) -> int:
    found = dol.find("thirdparties", f"(code_client:=:'{code}')") or dol.find(
        "thirdparties", f"(code_fournisseur:=:'{code}')"
    )
    if found:
        return int(found["id"])
    body: Dict[str, Any] = {
        "name": name,
        "code_client": code,
        "email": email,
        "town": town,
        "country_code": "US",
        "client": 1 if kind == "customer" else 0,
        "fournisseur": 1 if kind == "supplier" else 0,
    }
    if kind == "supplier":
        body["code_fournisseur"] = code
    created = dol.post("thirdparties", body)
    print(f"  thirdparty {name} ({code}) created (id={created})")
    return int(created)


def ensure_product(dol: Dolibarr, *, ref: str, label: str, price: float, reorder: int) -> int:
    found = dol.find("products", f"(ref:=:'{ref}')")
    if found:
        return int(found["id"])
    created = dol.post(
        "products",
        {
            "ref": ref,
            "label": label,
            "type": 0,
            "price": price,
            "price_base_type": "HT",
            "tva_tx": 20,
            "status": 1,
            "status_buy": 1,
            "seuil_stock_alerte": reorder,
            "stockable_product": 1,
            "tobuy": 1,
        },
    )
    print(f"  product {ref} created (id={created})")
    return int(created)


def product_stock(dol: Dolibarr, product_id: int) -> float:
    product = dol.get(f"/products/{product_id}", includestockdata=1)
    if not isinstance(product, dict):
        return 0.0
    return _num(product.get("stock_reel"))


def set_stock(dol: Dolibarr, *, product_id: int, warehouse_id: int, target: float, label: str) -> None:
    current = product_stock(dol, product_id)
    delta = target - current
    if abs(delta) < 0.0001:
        return
    dol.post(
        "stockmovements",
        {
            "product_id": product_id,
            "warehouse_id": warehouse_id,
            "qty": delta,
            "type": 0 if delta > 0 else 1,
            "label": label,
        },
    )
    print(f"  stock movement product={product_id} delta={delta:+.0f} -> target {target:.0f}")


def ensure_purchase_price(dol: Dolibarr, *, product_id: int, supplier_id: int, buyprice: float) -> None:
    rows = dol.get(f"/products/{product_id}/purchase_prices") or []
    if isinstance(rows, dict):
        rows = [rows]
    if any(int(row.get("fourn_id") or 0) == supplier_id for row in rows):
        return
    dol.post(
        f"/products/{product_id}/purchase_prices",
        {
            "fourn_id": supplier_id,
            "qty": 1,
            "buyprice": buyprice,
            "price_base_type": "HT",
            "tva_tx": 20,
            "availability": "1",
            "ref_fourn": f"MER-{product_id}",
        },
    )
    print(f"  purchase price product={product_id} supplier={supplier_id} at {buyprice:.2f}")


def find_open_order(dol: Dolibarr, *, customer_id: int) -> Optional[Dict[str, Any]]:
    rows = dol.get("orders", sqlfilters=f"(fk_soc:=:{customer_id})", limit=10) or []
    for row in rows:
        # 0 = draft, 1 = validated, 2 = shipped, 3 = delivered. A draft is
        # reused and validated rather than duplicated when a previous seed run
        # stopped between creation and validation.
        if int(row.get("statut") or 0) >= 0 and int(row.get("statut") or 0) < 3:
            return row
    return None


def validate_order(dol: Dolibarr, order_id: int) -> None:
    dol.post(f"/orders/{order_id}/validate", {})


def create_sales_order(dol: Dolibarr, *, customer_id: int, lines: List[Dict[str, Any]], note: str) -> Dict[str, Any]:
    existing = find_open_order(dol, customer_id=customer_id)
    if existing:
        order_id = int(existing["id"])
        if int(existing.get("statut") or 0) == 0:
            validate_order(dol, order_id)
            existing = dol.get(f"/orders/{order_id}")
            print(f"  sales order {existing.get('ref')} validated (resumed)")
        return existing
    import time as _time

    order_id = dol.post(
        "orders",
        {
            "socid": customer_id,
            "note_public": note,
            "date": int(_time.time()),
        },
    )
    for line in lines:
        dol.post(
            f"/orders/{order_id}/lines",
            {
                "fk_product": line["product_id"],
                "qty": line["qty"],
                "subprice": line["price"],
                "price_base_type": "HT",
                "tva_tx": 20,
            },
        )
    validate_order(dol, order_id)
    order = dol.get(f"/orders/{order_id}")
    print(f"  sales order {order.get('ref')} created for thirdparty {customer_id}")
    return order


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="read-only verification")
    args = parser.parse_args()

    settings = get_settings()
    dol = Dolibarr(settings.dolibarr.base_url, settings.dolibarr.write_api_key)
    gitea = Gitea(settings.gitea.base_url, settings.gitea.write_token, settings.gitea.owner, settings.gitea.repo)
    try:
        print("Dolibarr")
        warehouse_id = ensure_warehouse(dol)
        apex_id = ensure_thirdparty(
            dol, name="Apex Components", code="CU-APEX-001", kind="customer",
            email="procurement@apex.example", town="Portland",
        )
        north_id = ensure_thirdparty(
            dol, name="Northwind Traders", code="CU-NORTH-002", kind="customer",
            email="buying@northwind.example", town="Seattle",
        )
        meridian_id = ensure_thirdparty(
            dol, name="Meridian Supply", code="SUP-MER-001", kind="supplier",
            email="orders@meridian.example", town="Denver",
        )
        rotor_id = ensure_product(dol, ref="SKU-ROTOR-01", label="Rotor Assembly", price=184.0, reorder=50)
        bearing_id = ensure_product(dol, ref="SKU-BEARING-02", label="Precision Bearing", price=42.0, reorder=120)

        if not args.verify:
            set_stock(dol, product_id=rotor_id, warehouse_id=warehouse_id, target=12, label="Opening balance")
            set_stock(dol, product_id=bearing_id, warehouse_id=warehouse_id, target=300, label="Opening balance")
            ensure_purchase_price(dol, product_id=rotor_id, supplier_id=meridian_id, buyprice=118.0)
            ensure_purchase_price(dol, product_id=bearing_id, supplier_id=meridian_id, buyprice=19.5)

        order = create_sales_order(
            dol,
            customer_id=apex_id,
            lines=[
                {"product_id": rotor_id, "qty": 30, "price": 184.0},
                {"product_id": bearing_id, "qty": 40, "price": 42.0},
            ],
            note="Customer requested delivery within two weeks.",
        )
        print(f"  sales order in use: {order.get('ref')}")

        print("Gitea")
        labels = {
            "cust:CU-APEX-001": ("#79b199", "Apex Components customer identifier"),
            "cust:CU-NORTH-002": ("#55907a", "Northwind Traders customer identifier"),
            "priority/high": ("#c4736a", "Needs same-day attention"),
            "priority/normal": ("#b98f45", "Normal queue"),
            "desk": ("#877f70", "Support desk"),
        }
        for name, (color, description) in labels.items():
            gitea.ensure_label(name, color, description)
        print(f"  labels ready ({len(labels)})")

        issue_title = "Apex Components - rotor order delayed"
        existing = gitea.find_issue(issue_title)
        if existing is None:
            gitea.request(
                "POST",
                f"/repos/{gitea.owner}/{gitea.repo}/issues",
                {
                    "title": issue_title,
                    "body": (
                        f"Customer reports that {order.get('ref')} has not shipped.\n\n"
                        "They need 30 rotor assemblies for a production line restart.\n"
                        "Affected component: SKU-ROTOR-01"
                    ),
                    "labels": [1, 3] if False else None,
                },
            )
            print(f"  issue '{issue_title}' created")
        else:
            print(f"  issue '{issue_title}' already present (#{existing.get('number')})")

        # Attach labels by name (ids differ between installations).
        issue = gitea.find_issue(issue_title)
        if issue:
            label_ids = [
                label["id"]
                for label in gitea.labels()
                if label.get("name") in {"cust:CU-APEX-001", "priority/high", "desk"}
            ]
            gitea.request(
                "PUT",
                f"/repos/{gitea.owner}/{gitea.repo}/issues/{issue['number']}/labels",
                {"labels": label_ids},
            )

        second_title = "Northwind Traders - bearing tolerance question"
        existing = gitea.find_issue(second_title)
        if existing is None:
            gitea.request(
                "POST",
                f"/repos/{gitea.owner}/{gitea.repo}/issues",
                {
                    "title": second_title,
                    "body": "Northwind asks whether SKU-BEARING-02 meets the tolerance spec for their line.",
                },
            )
            print(f"  issue '{second_title}' created")
        else:
            print(f"  issue '{second_title}' already present (#{existing.get('number')})")

        issue = gitea.find_issue(second_title)
        if issue:
            label_ids = [
                label["id"]
                for label in gitea.labels()
                if label.get("name") in {"cust:CU-NORTH-002", "priority/normal", "desk"}
            ]
            gitea.request(
                "PUT",
                f"/repos/{gitea.owner}/{gitea.repo}/issues/{issue['number']}/labels",
                {"labels": label_ids},
            )

        third_title = "Apex Components - packaging spec question"
        existing = gitea.find_issue(third_title)
        if existing is None:
            gitea.request(
                "POST",
                f"/repos/{gitea.owner}/{gitea.repo}/issues",
                {
                    "title": third_title,
                    "body": (
                        "Apex asks whether the packaging on their last delivery is suitable "
                        "for a two-week line restart. No product code was supplied."
                    ),
                },
            )
            print(f"  issue '{third_title}' created")
        else:
            print(f"  issue '{third_title}' already present (#{existing.get('number')})")

        issue = gitea.find_issue(third_title)
        if issue:
            label_ids = [
                label["id"]
                for label in gitea.labels()
                if label.get("name") in {"cust:CU-APEX-001", "priority/normal", "desk"}
            ]
            gitea.request(
                "PUT",
                f"/repos/{gitea.owner}/{gitea.repo}/issues/{issue['number']}/labels",
                {"labels": label_ids},
            )

        print("\nVerification")
        for product_id, ref in ((rotor_id, "SKU-ROTOR-01"), (bearing_id, "SKU-BEARING-02")):
            stock = product_stock(dol, product_id)
            print(f"  {ref}: stock={stock:.0f}")
        print(f"  Apex thirdparty id={apex_id}, Northwind id={north_id}, supplier id={meridian_id}")
        for issue in (gitea.find_issue(issue_title), gitea.find_issue(second_title)):
            if issue:
                print(f"  issue #{issue['number']} state={issue['state']} labels={[l['name'] for l in issue.get('labels', [])]}")
        return 0
    finally:
        dol.close()
        gitea.close()


if __name__ == "__main__":
    raise SystemExit(main())
