from datetime import datetime, timezone
from typing import Optional
import uuid

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .db import get_connection, init_db

app = FastAPI(
    title="Pulse Support Desk & SLA Engine",
    description="Legacy customer support ticketing, escalation, and SLA credit service.",
    version="2.1.0",
)


@app.on_event("startup")
def startup_event() -> None:
    init_db()


class TicketCreate(BaseModel):
    customer_id: str
    customer_name: str
    order_id: Optional[str] = None
    shipment_id: Optional[str] = None
    subject: str
    priority: str = Field(default="P2_HIGH")
    assigned_agent: str = Field(default="Priya Nair")
    sla_breach_risk: str = Field(default="MEDIUM")


class EscalateRequest(BaseModel):
    reason: str = Field(..., description="Reason for escalating the ticket")
    escalated_by: str = Field(default="synapse-agent")


class NoteCreate(BaseModel):
    author: str = Field(default="synapse-agent")
    body: str


class CreditIssueRequest(BaseModel):
    ticket_id: str
    customer_id: str
    order_id: str
    credit_pct: float = Field(..., gt=0, le=50)
    credit_amount: float = Field(..., gt=0)
    reason: str
    approved_by: str = Field(default="ops-director")
    idempotency_key: Optional[str] = Field(default=None)


@app.get("/health")
def health():
    """Return service health and open ticket count."""
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM tickets WHERE status != 'RESOLVED'").fetchone()[0]
    conn.close()
    return {"service": "pulse-support-desk", "status": "healthy", "open_tickets": count}


@app.get("/tickets")
def list_tickets(
    status: Optional[str] = Query(default=None),
    priority: Optional[str] = Query(default=None),
    customer_id: Optional[str] = Query(default=None),
    shipment_id: Optional[str] = Query(default=None),
):
    """List support tickets with optional filters."""
    conn = get_connection()
    sql = "SELECT * FROM tickets WHERE 1=1"
    params = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if priority:
        sql += " AND priority = ?"
        params.append(priority)
    if customer_id:
        sql += " AND customer_id = ?"
        params.append(customer_id)
    if shipment_id:
        sql += " AND shipment_id = ?"
        params.append(shipment_id)
    sql += " ORDER BY CASE priority WHEN 'P1_CRITICAL' THEN 1 WHEN 'P2_HIGH' THEN 2 ELSE 3 END, created_at DESC"
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return {"tickets": [dict(r) for r in rows], "count": len(rows)}


@app.get("/tickets/by-customer/{customer_id}")
def get_tickets_by_customer(customer_id: str):
    """Retrieve all support tickets for a given customer ID."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM tickets WHERE customer_id = ? ORDER BY created_at DESC", (customer_id,)).fetchall()
    conn.close()
    return {"customer_id": customer_id, "tickets": [dict(r) for r in rows], "count": len(rows)}


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: str):
    """Retrieve a single ticket along with its notes and issued SLA credits."""
    conn = get_connection()
    t = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if not t:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    notes = conn.execute("SELECT * FROM ticket_notes WHERE ticket_id = ? ORDER BY note_id ASC", (ticket_id,)).fetchall()
    credits = conn.execute("SELECT * FROM sla_credits WHERE ticket_id = ? ORDER BY created_at DESC", (ticket_id,)).fetchall()
    conn.close()
    return {"ticket": dict(t), "notes": [dict(n) for n in notes], "credits": [dict(c) for c in credits]}


@app.post("/tickets", status_code=201)
def create_ticket(payload: TicketCreate):
    """Create a new customer support ticket."""
    conn = get_connection()
    ticket_id = f"TKT-{uuid.uuid4().hex[:4].upper()}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO tickets VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            ticket_id,
            payload.customer_id,
            payload.customer_name,
            payload.order_id,
            payload.shipment_id,
            payload.subject,
            payload.priority,
            "OPEN",
            payload.assigned_agent,
            payload.sla_breach_risk,
            now,
            now,
        ),
    )
    conn.commit()
    created = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    conn.close()
    return {"ticket": dict(created)}


@app.post("/tickets/{ticket_id}/escalate")
def escalate_ticket(ticket_id: str, payload: EscalateRequest):
    """Escalate an open ticket to P1_CRITICAL / ESCALATED and append an audit note."""
    conn = get_connection()
    t = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if not t:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    if t["status"] == "ESCALATED":
        # Idempotent replay: escalation is a state transition, not an append-only event.
        conn.close()
        return {"ticket": dict(t), "idempotent_replay": True}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "UPDATE tickets SET status = 'ESCALATED', priority = 'P1_CRITICAL', sla_breach_risk = 'CRITICAL', updated_at = ? WHERE ticket_id = ?",
        (now, ticket_id),
    )
    conn.execute(
        "INSERT INTO ticket_notes (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
        (ticket_id, payload.escalated_by, f"[ESCALATED] {payload.reason}", now),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    conn.close()
    return {"ticket": dict(updated)}


@app.post("/tickets/{ticket_id}/notes")
def add_ticket_note(ticket_id: str, payload: NoteCreate):
    """Append an internal or customer-facing note to a ticket."""
    conn = get_connection()
    t = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if not t:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO ticket_notes (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
        (ticket_id, payload.author, payload.body, now),
    )
    conn.execute("UPDATE tickets SET updated_at = ? WHERE ticket_id = ?", (now, ticket_id))
    conn.commit()
    conn.close()
    return {"status": "note_added", "ticket_id": ticket_id}


@app.get("/sla/policies")
def list_sla_policies():
    """Return SLA policy thresholds and delay credit percentages by customer tier."""
    conn = get_connection()
    rows = conn.execute("SELECT * FROM sla_policies ORDER BY max_response_hours ASC").fetchall()
    conn.close()
    return {"policies": [dict(r) for r in rows]}


@app.post("/sla/credits", status_code=201)
def issue_sla_credit(payload: CreditIssueRequest):
    """Issue an SLA delay credit tied to a ticket and order with mutation-boundary idempotency."""
    conn = get_connection()
    if payload.idempotency_key:
        existing = conn.execute(
            "SELECT * FROM sla_credits WHERE idempotency_key = ?", (payload.idempotency_key,)
        ).fetchone()
        if existing:
            conn.close()
            return {"credit": dict(existing), "idempotent_replay": True}
    t = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (payload.ticket_id,)).fetchone()
    if not t:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Ticket {payload.ticket_id} not found")
    credit_id = f"CRD-{uuid.uuid4().hex[:6].upper()}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "INSERT INTO sla_credits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            credit_id,
            payload.ticket_id,
            payload.customer_id,
            payload.order_id,
            payload.credit_pct,
            round(payload.credit_amount, 2),
            payload.reason,
            payload.approved_by,
            payload.idempotency_key,
            now,
        ),
    )
    conn.execute(
        "INSERT INTO ticket_notes (ticket_id, author, body, created_at) VALUES (?, ?, ?, ?)",
        (
            payload.ticket_id,
            payload.approved_by,
            f"[SLA CREDIT ISSUED] {credit_id}: {payload.credit_pct}% (${payload.credit_amount:,.2f}) — {payload.reason}",
            now,
        ),
    )
    conn.commit()
    created = conn.execute("SELECT * FROM sla_credits WHERE credit_id = ?", (credit_id,)).fetchone()
    conn.close()
    return {"credit": dict(created)}
