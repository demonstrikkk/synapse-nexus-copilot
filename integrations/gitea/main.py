"""Gitea read-only adapter.

Gitea is a Go application, not a FastAPI service, so the Synapse CLI cannot scan
its source directly. This adapter is the documented integration surface: a
small, typed, strictly read-only FastAPI facade over the official Gitea REST
API. Synapse generates the MCP server from this file; every call it exposes
still reads live Gitea records through the real REST API.

Run from the repository root:

    uvicorn integrations.gitea.main:app --host 127.0.0.1 --port 8122
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI, HTTPException, Query  # noqa: E402

from agent_orchestrator.config import ConfigError, require_gitea_read  # noqa: E402
from agent_orchestrator.integrations.gitea_client import (  # noqa: E402
    GiteaClient,
    GiteaError,
    GiteaNotFound,
)

app = FastAPI(title="Gitea Read-Only Adapter", version="1.0.0")


def _client() -> GiteaClient:
    try:
        return GiteaClient(require_gitea_read(), read_only=True)
    except ConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _fail(exc: GiteaError) -> HTTPException:
    if isinstance(exc, GiteaNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    return HTTPException(status_code=502, detail=str(exc))


@app.get("/health")
def health() -> dict:
    """Report adapter health, the authenticated Gitea user and the desk repository."""
    client = _client()
    try:
        who = client.whoami()
        repo = client.repository()
    except GiteaError as exc:
        raise _fail(exc) from exc
    return {
        "status": "ok",
        "gitea_user": who.get("user"),
        "base_url": client.base_url,
        "repository": repo.get("full_name"),
        "open_issues": repo.get("open_issues"),
        "read_only": True,
    }


@app.get("/issues")
def list_issues(
    state: str = Query("open", description="open, closed or all"),
    label: str = Query("", description="Comma-separated label names"),
    limit: int = Query(50, ge=1, le=100),
) -> dict:
    """List issues in the support repository, optionally filtered by state or label."""
    client = _client()
    try:
        rows = client.list_issues(state=state or "open", label=label or "", limit=limit)
    except GiteaError as exc:
        raise _fail(exc) from exc
    return {"issues": rows, "count": len(rows)}


@app.get("/issues/{number}")
def get_issue(number: int) -> dict:
    """Read one issue by number, including its labels and comment count."""
    client = _client()
    try:
        return {"issue": client.get_issue(number)}
    except GiteaError as exc:
        raise _fail(exc) from exc


@app.get("/issues/{number}/comments")
def list_comments(number: int) -> dict:
    """List the comments on one issue in chronological order."""
    client = _client()
    try:
        rows = client.list_comments(number)
    except GiteaError as exc:
        raise _fail(exc) from exc
    return {"comments": rows, "count": len(rows)}


@app.get("/labels")
def list_labels() -> dict:
    """List the labels configured on the support repository."""
    client = _client()
    try:
        rows = client.list_labels()
    except GiteaError as exc:
        raise _fail(exc) from exc
    return {"labels": rows, "count": len(rows)}
