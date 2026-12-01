from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .db import get_connection, init_db

app = FastAPI(
    title="Nexus Orders & Supply Chain ERP",
    description="Legacy internal ERP service managing customers, inventory, orders, shipments, and supplier reorders.",
    version="1.4.2",
)


@app.on_event("startup")
def startup_event() -> None:
    init_db()


class ReorderCreate(BaseModel):
    sku: str = Field(..., description="Inventory SKU to reorder")
    qty: int = Field(..., gt=0, description="Quantity to order from supplier")
    created_by: str = Field(default="synapse-agent", description="Requester identifier")
    idempotency_key: Optional[str] = Field(default=None)


class ShipmentStatusUpdate(BaseModel):
    status: str = Field(..., description="New shipment status, e.g. IN_TRANSIT, DELAYED_CUSTOMS, EXPEDITED, DELIVERED")
    delay_reason: Optional[str] = Field(default=None, description="Updated delay reason if applicable")
    eta_days_late: int = Field(default=0, ge=0, description="Estimated days late")


@app.get("/health")
def health():
    """Return service health and database connectivity status."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    conn.close()
    return {"service": "nexus-orders-erp", "status": "healthy", "orders_count": count}


@app.get("/customers")
def list_customers(tier: Optional[str] = Query(default=None, description="Filter by customer tier")):
    """List all enterprise customers, optionally filtered by tier."""
    conn = get_connection()
    if tier:
        rows = conn.execute("SELECT * FROM customers WHERE tier = ? ORDER BY contract_value DESC", (tier,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM customers ORDER BY contract_value DESC").fetchall()
    conn.close()
    return {"customers": [dict(r) for r in rows]}


@app.get("/customers/{customer_id}")
def get_customer(customer_id: str):
    """Get customer profile and their associated orders."""
    conn = get_connection()
    cust = conn.execute("SELECT * FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
    if not cust:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Customer {customer_id} not found")
    orders = conn.execute("SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC", (customer_id,)).fetchall()
    conn.close()
    return {"customer": dict(cust), "orders": [dict(o) for o in orders]}


@app.get("/orders")
def list_orders(
    status: Optional[str] = Query(default=None, description="Filter by order status"),
    shipment_id: Optional[str] = Query(default=None, description="Filter by shipment ID"),
):
    """List orders with customer and shipment context."""
    conn = get_connection()
    sql = """
        SELECT o.*, c.name AS customer_name, c.tier AS customer_tier, c.account_owner,
               s.status AS shipment_status, s.delay_reason, s.eta_days_late
        FROM orders o
        JOIN customers c ON o.customer_id = c.customer_id
        LEFT JOIN shipments s ON o.shipment_id = s.shipment_id
        WHERE 1=1
    """
    params = []
    if status:
        sql += " AND o.status = ?"
        params.append(status)
    if shipment_id:
        sql += " AND o.shipment_id = ?"
        params.append(shipment_id)
    sql += " ORDER BY o.created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return {"orders": [dict(r) for r in rows]}


@app.get("/orders/{order_id}")
def get_order(order_id: str):
    """Get full details for a single order including customer, SKU, and shipment."""
    conn = get_connection()
    row = conn.execute(
        """
        SELECT o.*, c.name AS customer_name, c.tier AS customer_tier, c.account_owner,
               i.name AS sku_name, s.carrier, s.status AS shipment_status, s.delay_reason, s.eta_days_late
        FROM orders o
        JOIN customers c ON o.customer_id = c.customer_id
        JOIN inventory i ON o.sku = i.sku
        LEFT JOIN shipments s ON o.shipment_id = s.shipment_id
        WHERE o.order_id = ?
        """,
        (order_id,),
    ).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Order {order_id} not found")
    return {"order": dict(row)}


@app.get("/shipments/delayed")
def get_delayed_shipments():
    """Return all delayed shipments along with impacted orders and customers."""
    conn = get_connection()
    ships = conn.execute(
        "SELECT * FROM shipments WHERE status LIKE 'DELAYED%' ORDER BY eta_days_late DESC"
    ).fetchall()
    results = []
    for s in ships:
        impacted = conn.execute(
            """
            SELECT o.order_id, o.customer_id, c.name AS customer_name, c.tier, c.account_owner,
                   o.sku, o.qty, o.total_amount
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE o.shipment_id = ?
            """,
            (s["shipment_id"],),
        ).fetchall()
        item = dict(s)
        item["impacted_orders"] = [dict(i) for i in impacted]
        item["total_revenue_at_risk"] = sum(i["total_amount"] for i in impacted)
        results.append(item)
    conn.close()
    return {"delayed_shipments": results, "count": len(results)}


@app.get("/shipments/{shipment_id}")
def get_shipment(shipment_id: str):
    """Get a single shipment and all orders carried on it."""
    conn = get_connection()
    s = conn.execute("SELECT * FROM shipments WHERE shipment_id = ?", (shipment_id,)).fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Shipment {shipment_id} not found")
    orders = conn.execute(
        """
        SELECT o.*, c.name AS customer_name, c.tier
        FROM orders o JOIN customers c ON o.customer_id = c.customer_id
        WHERE o.shipment_id = ?
        """,
        (shipment_id,),
    ).fetchall()
    conn.close()
    return {"shipment": dict(s), "orders": [dict(o) for o in orders]}


@app.patch("/shipments/{shipment_id}/status")
def update_shipment_status(shipment_id: str, payload: ShipmentStatusUpdate):
    """Update the status and delay metadata of a shipment."""
    conn = get_connection()
    s = conn.execute("SELECT * FROM shipments WHERE shipment_id = ?", (shipment_id,)).fetchone()
    if not s:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Shipment {shipment_id} not found")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "UPDATE shipments SET status = ?, delay_reason = ?, eta_days_late = ?, updated_at = ? WHERE shipment_id = ?",
        (payload.status, payload.delay_reason, payload.eta_days_late, now, shipment_id),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM shipments WHERE shipment_id = ?", (shipment_id,)).fetchone()
    conn.close()
    return {"shipment": dict(updated)}


@app.get("/inventory")
def list_inventory():
    """List all warehouse inventory SKUs and stock levels."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM inventory ORDER BY stock_qty ASC").fetchall()
    conn.close()
    return {"inventory": [dict(r) for r in rows]}


@app.get("/inventory/low-stock")
def get_low_stock_inventory():
    """Find inventory items where current stock is at or below reorder_point."""
    conn = get_connection()
    rows = conn.execute(
        "SELECT *, (reorder_point * 2 - stock_qty) AS recommended_reorder_qty FROM inventory WHERE stock_qty <= reorder_point ORDER BY (stock_qty - reorder_point) ASC"
    ).fetchall()
    conn.close()
    items = []
    for r in rows:
        d = dict(r)
        d["estimated_reorder_cost"] = round(d["recommended_reorder_qty"] * d["unit_cost"], 2)
        items.append(d)
    return {"low_stock_items": items, "count": len(items)}


@app.get("/reorders")
def list_reorders():
    """List all purchase reorders submitted to suppliers."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM reorders ORDER BY created_at DESC").fetchall()
    conn.close()
    return {"reorders": [dict(r) for r in rows]}


@app.post("/reorders", status_code=201)
def create_reorder(payload: ReorderCreate):
    """Submit a new purchase reorder with mutation-boundary idempotency."""
    conn = get_connection()
    if payload.idempotency_key:
        existing = conn.execute(
            "SELECT * FROM reorders WHERE idempotency_key = ?", (payload.idempotency_key,)
        ).fetchone()
        if existing:
            conn.close()
            return {"reorder": dict(existing), "idempotent_replay": True}
    item = conn.execute("SELECT * FROM inventory WHERE sku = ?", (payload.sku,)).fetchone()
    if not item:
        conn.close()
        raise HTTPException(status_code=404, detail=f"SKU {payload.sku} not found")
    reorder_id = f"PO-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    est_cost = round(payload.qty * item["unit_cost"], 2)
    conn.execute(
        "INSERT INTO reorders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reorder_id, payload.sku, payload.qty, item["supplier_name"], est_cost, "SUBMITTED", payload.created_by, payload.idempotency_key, now),
    )
    conn.commit()
    created = conn.execute("SELECT * FROM reorders WHERE reorder_id = ?", (reorder_id,)).fetchone()
    conn.close()
    return {"reorder": dict(created)}
