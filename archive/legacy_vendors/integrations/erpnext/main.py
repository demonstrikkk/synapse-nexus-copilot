"""ERPNext read-only adapter.

ERPNext is a Frappe application, not a FastAPI service, so the Synapse CLI
cannot scan its source directly. This adapter is the documented integration
surface: a small, typed, strictly read-only FastAPI facade over the official
Frappe REST API. Synapse generates the MCP server from this file; every call it
exposes still reads live ERPNext records through the real REST API.

Run from the repository root:

    uvicorn integrations.erpnext.main:app --host 0.0.0.0 --port 8111
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, Query  # noqa: E402

from agent_orchestrator.config import ConfigError, require_erpnext_read  # noqa: E402
from agent_orchestrator.integrations.erpnext_client import (  # noqa: E402
    ERPNextClient,
    ERPNextError,
    ERPNextNotFound,
)

app = FastAPI(title="ERPNext Read-Only Adapter", version="1.0.0")


def _client() -> ERPNextClient:
    try:
        return ERPNextClient(require_erpnext_read(), read_only=True)
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _fail(exc: ERPNextError) -> HTTPException:
    if isinstance(exc, ERPNextNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@app.get("/health")
def health() -> dict:
    """Report adapter health and the authenticated ERPNext integration user."""
    client = _client()
    try:
        who = client.whoami()
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"status": "ok", "erpnext_user": who.get("user"), "base_url": client.base_url, "read_only": True}


@app.get("/customers")
def list_customers(search: str = Query("", description="Customer name, id, or email fragment"), limit: int = Query(25, ge=1, le=100)) -> dict:
    """List ERPNext customers, optionally filtered by a search fragment."""
    client = _client()
    try:
        rows = client.list_customers(search=search or None, limit=limit)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"customers": rows, "count": len(rows)}


@app.get("/customers/{name}")
def get_customer(name: str) -> dict:
    """Read one ERPNext customer document by its document id."""
    client = _client()
    try:
        return {"customer": client.get_customer(name)}
    except ERPNextError as exc:
        raise _fail(exc) from exc


@app.get("/sales-orders")
def list_sales_orders(
    customer: str = Query("", description="ERPNext customer id"),
    status: str = Query("", description="ERPNext sales order status"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List ERPNext sales orders, optionally filtered by customer or status."""
    client = _client()
    try:
        rows = client.list_sales_orders(customer=customer or None, status=status or None, limit=limit)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"sales_orders": rows, "count": len(rows)}


@app.get("/sales-orders/{name}")
def get_sales_order(name: str) -> dict:
    """Read one ERPNext sales order including its item rows and delivery dates."""
    client = _client()
    try:
        return {"sales_order": client.get_sales_order(name)}
    except ERPNextError as exc:
        raise _fail(exc) from exc


@app.get("/delivery-notes")
def list_delivery_notes(
    customer: str = Query("", description="ERPNext customer id"),
    sales_order: str = Query("", description="ERPNext sales order id"),
    limit: int = Query(25, ge=1, le=100),
) -> dict:
    """List ERPNext delivery notes for a customer or sales order."""
    client = _client()
    try:
        rows = client.list_delivery_notes(
            customer=customer or None, sales_order=sales_order or None, limit=limit
        )
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"delivery_notes": rows, "count": len(rows)}


@app.get("/items")
def list_items(search: str = Query("", description="Item name or code fragment"), limit: int = Query(50, ge=1, le=200)) -> dict:
    """List ERPNext items including reorder levels."""
    client = _client()
    try:
        rows = client.list_items(search=search or None, limit=limit)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"items": rows, "count": len(rows)}


@app.get("/items/{name}")
def get_item(name: str) -> dict:
    """Read one ERPNext item including supplier links and valuation."""
    client = _client()
    try:
        return {"item": client.get_item(name)}
    except ERPNextError as exc:
        raise _fail(exc) from exc


@app.get("/bins")
def list_bins(
    item_code: str = Query("", description="ERPNext item code"),
    warehouse: str = Query("", description="ERPNext warehouse"),
) -> dict:
    """Read ERPNext stock rows (actual, projected and reserved quantities)."""
    client = _client()
    try:
        rows = client.list_bins(item_code=item_code or None, warehouse=warehouse or None)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"bins": rows, "count": len(rows)}


@app.get("/suppliers")
def list_suppliers(search: str = Query("", description="Supplier name fragment"), limit: int = Query(25, ge=1, le=100)) -> dict:
    """List ERPNext suppliers."""
    client = _client()
    try:
        rows = client.list_suppliers(search=search or None, limit=limit)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"suppliers": rows, "count": len(rows)}


@app.get("/purchase-orders")
def list_purchase_orders(
    supplier: str = Query("", description="Supplier id"),
    status: str = Query("", description="ERPNext purchase order status"),
) -> dict:
    """List ERPNext purchase orders for a supplier or status."""
    client = _client()
    try:
        rows = client.list_purchase_orders(supplier=supplier or None, status=status or None)
    except ERPNextError as exc:
        raise _fail(exc) from exc
    return {"purchase_orders": rows, "count": len(rows)}
