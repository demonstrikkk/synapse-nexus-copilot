"""Dolibarr read-only adapter.

Dolibarr is a PHP application, not a FastAPI service, so the Synapse CLI cannot
scan its source directly. This adapter is the documented integration surface: a
small, typed, strictly read-only FastAPI facade over the official Dolibarr REST
API. Synapse generates the MCP server from this file; every call it exposes
still reads live Dolibarr records through the real REST API.

Run from the repository root:

    uvicorn integrations.dolibarr.main:app --host 127.0.0.1 --port 8121
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, Query  # noqa: E402

from agent_orchestrator.config import ConfigError, require_dolibarr_read  # noqa: E402
from agent_orchestrator.integrations.dolibarr_client import (  # noqa: E402
    DolibarrClient,
    DolibarrError,
    DolibarrNotFound,
)

app = FastAPI(title="Dolibarr Read-Only Adapter", version="1.0.0")


def _client() -> DolibarrClient:
    try:
        return DolibarrClient(require_dolibarr_read(), read_only=True)
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _fail(exc: DolibarrError) -> HTTPException:
    if isinstance(exc, DolibarrNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@app.get("/health")
def health() -> dict:
    """Report adapter health and the authenticated Dolibarr user."""
    client = _client()
    try:
        who = client.whoami()
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {
        "status": "ok",
        "dolibarr_user": who.get("user"),
        "base_url": client.base_url,
        "read_only": True,
    }


@app.get("/customers")
def list_customers(
    search: str = Query("", description="Customer name, code, id, or email fragment"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List Dolibarr customers, optionally filtered by a search fragment."""
    client = _client()
    try:
        rows = client.list_customers(search=search or None, limit=limit)
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {"customers": rows, "count": len(rows)}


@app.get("/customers/{customer_id}")
def get_customer(customer_id: int) -> dict:
    """Read one Dolibarr customer by its numeric id."""
    client = _client()
    try:
        return {"customer": client.get_customer(customer_id)}
    except DolibarrError as exc:
        raise _fail(exc) from exc


@app.get("/suppliers")
def list_suppliers(
    search: str = Query("", description="Supplier name, code or email fragment"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List Dolibarr suppliers, optionally filtered by a search fragment."""
    client = _client()
    try:
        rows = client.list_suppliers(search=search or None, limit=limit)
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {"suppliers": rows, "count": len(rows)}


@app.get("/products")
def list_products(
    search: str = Query("", description="Product reference or label fragment"),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    """List Dolibarr products including current stock and reorder level."""
    client = _client()
    try:
        rows = client.list_products(search=search or None, limit=limit)
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {"products": rows, "count": len(rows)}


@app.get("/products/{product_id}")
def get_product(product_id: int) -> dict:
    """Read one Dolibarr product including current stock and reorder level."""
    client = _client()
    try:
        return {"product": client.get_product(product_id)}
    except DolibarrError as exc:
        raise _fail(exc) from exc


@app.get("/sales-orders")
def list_sales_orders(
    customer_id: int = Query(0, description="Dolibarr customer id"),
    status: str = Query("", description="DRAFT, VALIDATED, APPROVED or CLOSED"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List Dolibarr sales orders, optionally filtered by customer or status."""
    client = _client()
    try:
        rows = client.list_sales_orders(
            customer_id=customer_id or None,
            status=status or None,
            limit=limit,
        )
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {"sales_orders": rows, "count": len(rows)}


@app.get("/sales-orders/{order_id}")
def get_sales_order(order_id: int) -> dict:
    """Read one Dolibarr sales order including its product lines."""
    client = _client()
    try:
        return {"sales_order": client.get_sales_order(order_id)}
    except DolibarrError as exc:
        raise _fail(exc) from exc


@app.get("/supplier-orders")
def list_supplier_orders(
    supplier_id: int = Query(0, description="Dolibarr supplier id"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List Dolibarr supplier orders, optionally filtered by supplier."""
    client = _client()
    try:
        rows = client.list_supplier_orders(supplier_id=supplier_id or None, limit=limit)
    except DolibarrError as exc:
        raise _fail(exc) from exc
    return {"supplier_orders": rows, "count": len(rows)}
