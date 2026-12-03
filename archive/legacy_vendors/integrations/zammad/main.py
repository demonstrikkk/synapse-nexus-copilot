"""Zammad read-only adapter.

Zammad is a Ruby application, which the Synapse CLI cannot scan. This adapter is
the documented integration surface: a typed, strictly read-only FastAPI facade
over Zammad's official REST API. Synapse generates the MCP server from this file
and every tool call still reads live Zammad records.

Run from the repository root:

    uvicorn integrations.zammad.main:app --host 0.0.0.0 --port 8112
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, Query  # noqa: E402

from agent_orchestrator.config import ConfigError, require_zammad_read  # noqa: E402
from agent_orchestrator.integrations.zammad_client import (  # noqa: E402
    ZammadClient,
    ZammadError,
    ZammadNotFound,
)

app = FastAPI(title="Zammad Read-Only Adapter", version="1.0.0")


def _client() -> ZammadClient:
    try:
        return ZammadClient(require_zammad_read(), read_only=True)
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _fail(exc: ZammadError) -> HTTPException:
    if isinstance(exc, ZammadNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


def _ticket(ticket) -> dict:
    return {
        "id": ticket.id,
        "number": ticket.number,
        "title": ticket.title,
        "state": ticket.state,
        "priority": ticket.priority,
        "group": ticket.group,
        "customer_id": ticket.customer_id,
        "organization_id": ticket.organization_id,
        "owner_id": ticket.owner_id,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
    }


@app.get("/health")
def health() -> dict:
    """Report adapter health and the authenticated Zammad integration user."""
    client = _client()
    try:
        result = client.ping()
    except ZammadError as exc:
        raise _fail(exc) from exc
    return {"status": "ok", "zammad_user": result.get("user"), "base_url": client.base_url, "read_only": True}


@app.get("/tickets")
def list_tickets(page: int = Query(1, ge=1), per_page: int = Query(25, ge=1, le=100)) -> dict:
    """List recent Zammad tickets with expanded state, priority and group names."""
    client = _client()
    try:
        rows = [_ticket(t) for t in client.list_tickets(page=page, per_page=per_page)]
    except ZammadError as exc:
        raise _fail(exc) from exc
    return {"tickets": rows, "count": len(rows)}


@app.get("/tickets/search")
def search_tickets(query: str = Query(..., description="Zammad search query, for example organization_id:42"), limit: int = Query(25, ge=1, le=100)) -> dict:
    """Search Zammad tickets using Zammad's search syntax."""
    client = _client()
    try:
        rows = [_ticket(t) for t in client.search_tickets(query, limit=limit)]
    except ZammadError as exc:
        raise _fail(exc) from exc
    return {"tickets": rows, "count": len(rows), "query": query}


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int) -> dict:
    """Read one Zammad ticket by id, including its state and priority."""
    client = _client()
    try:
        return {"ticket": _ticket(client.get_ticket(ticket_id))}
    except ZammadError as exc:
        raise _fail(exc) from exc


@app.get("/tickets/{ticket_id}/articles")
def list_articles(ticket_id: int) -> dict:
    """List the conversation articles attached to a Zammad ticket."""
    client = _client()
    try:
        return {"articles": client.list_articles(ticket_id)}
    except ZammadError as exc:
        raise _fail(exc) from exc


@app.get("/organizations/{organization_id}")
def get_organization(organization_id: int) -> dict:
    """Read one Zammad organization by id."""
    client = _client()
    try:
        return {"organization": client.get_organization(organization_id)}
    except ZammadError as exc:
        raise _fail(exc) from exc


@app.get("/organizations")
def search_organizations(query: str = Query(..., description="Organization name fragment"), limit: int = Query(10, ge=1, le=50)) -> dict:
    """Search Zammad organizations by name."""
    client = _client()
    try:
        return {"organizations": client.search_organizations(query, limit=limit)}
    except ZammadError as exc:
        raise _fail(exc) from exc


@app.get("/users/{user_id}")
def get_user(user_id: int) -> dict:
    """Read one Zammad user (the customer contact) by id."""
    client = _client()
    try:
        return {"user": client.get_user(user_id)}
    except ZammadError as exc:
        raise _fail(exc) from exc


@app.get("/users")
def search_users(query: str = Query(..., description="User name or email fragment"), limit: int = Query(10, ge=1, le=50)) -> dict:
    """Search Zammad users by name or email."""
    client = _client()
    try:
        return {"users": client.search_users(query, limit=limit)}
    except ZammadError as exc:
        raise _fail(exc) from exc
