"""Synapse Nexus v4 API.

All routes are under ``/api/nexus``. The legacy sandbox routes in
``agent_orchestrator/main.py`` remain mounted for the previous demo but are no
longer used by the product UI.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import time
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from ..auth import require_authenticated_user
from ..config import ConfigError, get_settings
from ..control_db import get_conn, record_audit, utc_now, verify_audit_chain
from ..evidence.model import load_evidence
from ..governance.approval import ApprovalError, SUPPORTED_ACTIONS
from ..integrations.mcp_hub import MCPHubError, get_hub
from ..integrations.synapse_cli import SynapseCLI, SynapseCLIError
from ..intelligence import entity_resolution
from ..orchestration.capabilities import CapabilityError, CapabilityReader
from ..persistence import repository
from ..runtime import get_runtime

router = APIRouter(prefix="/api/nexus", tags=["nexus-v4"])

PROJECT_ROOT = Path(__file__).resolve().parents[2]


# --------------------------------------------------------------------- models
class InvestigationRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)


class ApprovalRequest(BaseModel):
    investigation_id: str
    action_id: str


class DecisionRequest(BaseModel):
    approve: bool = True


class DiscoverRequest(BaseModel):
    mode: str = Field(default="auto", pattern="^(auto|custom)$")
    query: str = ""
    endpoints: Optional[List[str]] = None
    server_name: str = ""
    base_url: str = ""
    local: bool = False
    discover: bool = True


class ToolCallRequest(BaseModel):
    tool: str
    arguments: Dict[str, Any] = Field(default_factory=dict)


class BenchmarkRequest(BaseModel):
    capability: str = "dolibarr.list_customers"
    arguments: Dict[str, Any] = Field(default_factory=lambda: {"search": "a", "limit": 5})


class CapabilityReviewRequest(BaseModel):
    enabled: bool
    version: Optional[int] = None


class ChangeEventRequest(BaseModel):
    source_system: str = Field(..., pattern="^(dolibarr|gitea)$")
    source_object_type: str = Field(..., min_length=1, max_length=50)
    source_record_id: str = Field(..., min_length=1, max_length=200)
    change_type: str = Field(..., min_length=1, max_length=50)
    occurred_at: str = Field(..., min_length=10, max_length=40)
    delivery_id: Optional[str] = Field(default=None, max_length=200)
    payload: Dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------- helpers
def _runtime():
    return get_runtime()


def _require_live() -> None:
    """Investigations need Dolibarr; Gitea is optional per capability."""
    if not get_settings().dolibarr.read_configured:
        raise HTTPException(
            status_code=409,
            detail={
                "status": "BLOCKED",
                "missing": ["Dolibarr: set DOLIBARR_BASE_URL and DOLIBARR_API_KEY"],
                "message": "Dolibarr is not configured.",
            },
        )


def _adapter_url(integration_id: str) -> str:
    settings = get_settings()
    if integration_id == "dolibarr":
        return settings.dolibarr_adapter_url
    return settings.gitea_adapter_url


def _mcp_spec(integration_id: str):
    """Resolve the recorded Synapse MCP server, or raise a truthful 409."""
    spec = _runtime().mcp_server_spec(integration_id)
    if spec is None:
        raise HTTPException(
            status_code=409,
            detail={
                "status": "NOT_AVAILABLE",
                "message": (
                    "No Synapse MCP server is available for this integration. Run a "
                    "hosted Synapse build (local=false) or a local build (local=true) first."
                ),
                "integration_id": integration_id,
            },
        )
    return spec


# ---------------------------------------------------------------------- status
@router.get("/status")
def status() -> Dict[str, Any]:
    rt = _runtime()
    health = rt.health()
    conn = get_conn()
    counts = {
        "investigations": conn.execute("SELECT COUNT(*) FROM investigations").fetchone()[0],
        "pending_approvals": conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'PENDING_APPROVAL'").fetchone()[0],
        "executions": conn.execute("SELECT COUNT(*) FROM workflow_executions").fetchone()[0],
        "verified_executions": conn.execute(
            "SELECT COUNT(*) FROM workflow_executions WHERE status = 'SUCCEEDED'"
        ).fetchone()[0],
    }
    conn.close()
    health["counts"] = counts
    health["builds"] = repository.list_builds(limit=10)
    health["integration_health"] = repository.list_integration_health()
    health["supported_actions"] = sorted(SUPPORTED_ACTIONS)
    return health


@router.get("/health")
def public_health() -> Dict[str, Any]:
    """Secret-free control-plane summary for the sign-in screen.

    The full ``/status`` payload includes configuration snapshots and counts and
    is reserved for authenticated operators. This endpoint only reports whether
    each dependency is reachable so an unauthenticated client can render the
    real state instead of an empty placeholder.
    """
    health = _runtime().health()
    synapse = health.get("synapse", {})
    return {
        "mode": health.get("mode"),
        "dolibarr": {"status": health.get("dolibarr", {}).get("status")},
        "gitea": {"status": health.get("gitea", {}).get("status")},
        "synapse": {
            "status": synapse.get("status"),
            "mcp": {
                "hosted_ready": (synapse.get("mcp") or {}).get("hosted_ready"),
                "transport_mode": (synapse.get("mcp") or {}).get("transport_mode"),
            },
        },
        "llm": {
            "status": health.get("llm", {}).get("status"),
            "provider": health.get("llm", {}).get("provider"),
            "model": health.get("llm", {}).get("model"),
        },
        "council": {"status": health.get("council", {}).get("status")},
        "missing_live_requirements": health.get("missing_live_requirements", []),
        "missing_write_requirements": health.get("missing_write_requirements", []),
    }


@router.get("/capabilities")
def capabilities() -> Dict[str, Any]:
    rt = _runtime()
    settings = get_settings()
    missing = settings.missing_live_requirements()
    if missing:
        return {
            "status": "BLOCKED",
            "missing": missing,
            "investigation_mode": settings.investigation_mode,
            "capabilities": [],
        }
    try:
        registry = rt.registry()
        return {
            "status": "READY",
            "investigation_mode": settings.investigation_mode,
            "registry_version": registry.version,
            "mcp_backed": registry.mcp_backed,
            "direct_backed": registry.direct_backed,
            "capabilities": registry.descriptors(),
        }
    except ConfigError as exc:
        return {
            "status": "BLOCKED",
            "missing": [str(exc)],
            "investigation_mode": settings.investigation_mode,
            "capabilities": [],
        }


@router.get("/capabilities/registry")
def capability_registry(version: Optional[int] = None) -> Dict[str, Any]:
    active = repository.get_active_registry_version()
    resolved = version or active
    return {
        "active_version": active,
        "version": resolved,
        "versions": repository.list_registry_versions(),
        "capabilities": repository.list_capability_registry(resolved),
    }


@router.get("/audit/verify")
def verify_audit(
    limit: int = Query(5000, ge=1, le=50000),
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if user["role"] not in {"admin", "operations_manager"}:
        raise HTTPException(
            status_code=403,
            detail="Only an administrator or operations manager can verify audit integrity.",
        )
    return verify_audit_chain(limit=limit)


@router.get("/relationships")
def relationships(
    investigation_id: Optional[str] = None,
    verification_status: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    return {
        "summary": repository.relationship_summary(),
        "relationships": repository.list_relationships(
            investigation_id=investigation_id,
            verification_status=verification_status,
            limit=limit,
        ),
    }


@router.get("/changes")
def list_changes(
    source_system: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    return {
        "events": repository.list_source_changes(limit=limit, source_system=source_system),
        "ordering": "received_at DESC; per-record sequence is authoritative",
    }


@router.post("/changes/ingest")
def ingest_change(req: ChangeEventRequest, request: Request) -> JSONResponse:
    """Receive a normalized vendor change event.

    Vendors cannot present a Nexus JWT, so this one public route is guarded by a
    shared secret and is idempotent by construction: a retried delivery returns
    the original event instead of creating a second one.
    """
    settings = get_settings()
    if not settings.webhook_secret:
        raise HTTPException(
            status_code=503,
            detail="Webhook ingestion is disabled: set NEXUS_WEBHOOK_SECRET.",
        )
    supplied = request.headers.get("x-nexus-webhook-secret", "")
    if not hmac.compare_digest(supplied, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook secret.")

    event = repository.record_source_change(
        source_system=req.source_system,
        source_object_type=req.source_object_type,
        source_record_id=req.source_record_id,
        change_type=req.change_type,
        occurred_at=req.occurred_at,
        payload=req.payload,
        delivery_id=req.delivery_id,
    )
    return JSONResponse(
        status_code=200 if event["duplicate"] else 202,
        content={"event": event, "duplicate": event["duplicate"]},
    )


@router.get("/changes/{event_id}")
def get_change(
    event_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    event = repository.get_source_change(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Unknown change event.")
    return {
        "event": event,
        "impact": event.get("impact") or repository.source_change_impact(event),
    }


@router.post("/changes/{event_id}/refresh")
def refresh_change(
    event_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if user["role"] not in {"admin", "operations_manager"}:
        raise HTTPException(
            status_code=403,
            detail="Only an administrator or operations manager can refresh a change impact.",
        )
    event = repository.refresh_source_change(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Unknown change event.")
    record_audit(
        user["username"],
        user["role"],
        "change.impact_refreshed",
        event_id,
        "OK",
        {"impact": event.get("impact")},
    )
    return {"event": event, "impact": event.get("impact")}


@router.post("/capabilities/{capability_id}/review")
def review_capability(
    capability_id: str,
    req: CapabilityReviewRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if user["role"] not in {"admin", "operations_manager"}:
        raise HTTPException(
            status_code=403,
            detail="Only an administrator or operations manager can review a discovered capability.",
        )
    try:
        updated = repository.set_capability_review(
            capability_id,
            enabled=req.enabled,
            reviewer=user["username"],
            version=req.version,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    _runtime().invalidate_registry()
    record_audit(
        user["username"],
        user["role"],
        "capability.reviewed",
        capability_id,
        "ENABLED" if req.enabled else "DISABLED",
        {"registry_version": updated["registry_version"]},
    )
    return {"capability": updated, "registry_version": updated["registry_version"]}


# --------------------------------------------------------------- investigations
@router.post("/investigations")
async def create_investigation(
    req: InvestigationRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    _require_live()
    rt = _runtime()
    try:
        result = await rt.investigation_engine().run(req.query, user["username"])
    except ConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_audit(user["username"], user["role"], "investigation.created", result["investigation_id"], result["status"], {})
    return result


@router.get("/investigations")
def list_investigations(limit: int = Query(25, ge=1, le=100)) -> Dict[str, Any]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM investigations ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    items = []
    for row in rows:
        data = json.loads(row["data_json"])
        items.append(
            {
                "investigation_id": row["investigation_id"],
                "query": row["query"],
                "intent": row["intent"],
                "headline": row["headline"],
                "status": row["status"],
                "confidence": row["confidence"],
                "created_at": row["created_at"],
                "findings": len(data.get("findings", [])),
                "evidence": len(data.get("evidence", [])),
                "proposed_actions": len(data.get("proposed_actions", [])),
            }
        )
    return {"investigations": items}


@router.get("/investigations/stream")
async def stream_investigation(query: str, request: Request) -> StreamingResponse:
    _require_live()
    # The global auth middleware consumes the single-use stream token and
    # places the authenticated identity here. A long-lived JWT is never
    # accepted in a query string.
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Missing stream authentication.")
    rt = _runtime()
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event_type: str, payload: Dict[str, Any]) -> None:
        await queue.put({"type": event_type, **payload})

    async def runner() -> None:
        try:
            result = await rt.investigation_engine().run(query, user["username"], emit=emit)
            await queue.put({"type": "result", "payload": result})
        except Exception as exc:  # surfaced to the client, never hidden
            await queue.put({"type": "error", "error": str(exc)})
        finally:
            await queue.put(None)

    async def event_gen() -> AsyncGenerator[str, None]:
        task = asyncio.create_task(runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item, default=str)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str) -> Dict[str, Any]:
    conn = get_conn()
    row = conn.execute("SELECT * FROM investigations WHERE investigation_id = ?", (investigation_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Investigation not found")
    data = json.loads(row["data_json"])
    return {
        "investigation": data,
        "events": repository.list_investigation_events(investigation_id),
        "steps": repository.list_investigation_steps(investigation_id),
        "evidence": load_evidence(investigation_id),
    }


@router.get("/investigations/{investigation_id}/events")
def get_events(investigation_id: str, after: int = Query(0, ge=0)) -> Dict[str, Any]:
    return {"events": repository.list_investigation_events(investigation_id, after_sequence=after)}


# ------------------------------------------------------------------- approvals
@router.get("/approvals")
def list_approvals() -> Dict[str, Any]:
    rt = _runtime()
    try:
        return {"approvals": rt.approvals().list()}
    except ConfigError:
        return {"approvals": []}


@router.post("/approvals")
async def propose_approval(
    req: ApprovalRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    _require_live()
    rt = _runtime()
    try:
        approval = await asyncio.to_thread(
            rt.approvals().propose, req.investigation_id, req.action_id, actor=user["username"], role=user["role"]
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    except ConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return approval


@router.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str,
    req: DecisionRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    _require_live()
    rt = _runtime()
    try:
        result = await asyncio.to_thread(
            rt.approvals().decide, approval_id, req.approve, actor=user["username"], role=user["role"]
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.http_status, detail=str(exc)) from exc
    except ConfigError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result


# ------------------------------------------------------------------ executions
@router.get("/executions")
def list_executions() -> Dict[str, Any]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM workflow_executions ORDER BY created_at DESC LIMIT 50").fetchall()
    conn.close()
    return {
        "executions": [
            {
                "execution_id": row["execution_id"],
                "investigation_id": row["investigation_id"],
                "approval_id": row["approval_id"],
                "action_type": row["workflow_name"],
                "status": row["status"],
                "steps": json.loads(row["steps_json"]),
                "verification": json.loads(row["verification_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in rows
        ],
        "receipts": repository.list_action_receipts(limit=50),
    }


# ----------------------------------------------------------------- integrations
@router.get("/integrations")
def list_integrations() -> Dict[str, Any]:
    rt = _runtime()
    settings = get_settings()
    health = rt.health()
    cli = SynapseCLI(settings.synapse)
    integrations = []
    for integration_id, display_name in (("dolibarr", "Dolibarr"), ("gitea", "Gitea")):
        latest = repository.get_latest_build(integration_id)
        tools = repository.list_generated_tools(latest["build_id"]) if latest else []
        spec = rt.mcp_server_spec(integration_id)
        integrations.append(
            {
                "integration_id": integration_id,
                "display_name": display_name,
                "adapter_url": _adapter_url(integration_id),
                "project_dir": settings.synapse.dolibarr_project_dir
                if integration_id == "dolibarr"
                else settings.synapse.gitea_project_dir,
                "read_configured": settings.dolibarr.read_configured
                if integration_id == "dolibarr"
                else settings.gitea.read_configured,
                "write_configured": settings.dolibarr.write_configured
                if integration_id == "dolibarr"
                else settings.gitea.write_configured,
                "health": health[integration_id],
                "latest_build": latest,
                "mcp": {
                    "available": spec is not None,
                    "transport": spec.transport if spec else None,
                    "server_id": spec.server_id if spec else None,
                    "server": spec.label if spec else None,
                },
                "tools": tools,
            }
        )
    return {
        "integrations": integrations,
        "synapse": {
            "available": cli.available,
            "executable": settings.synapse.executable,
            "diagnostics": cli.diagnostics() if cli.available else {"available": False},
            "mcp": health["synapse"].get("mcp"),
            "quota": health["synapse"].get("quota"),
        },
        "builds": repository.list_builds(limit=25),
    }


@router.post("/integrations/{integration_id}/test")
def test_integration(integration_id: str) -> Dict[str, Any]:
    if integration_id not in {"dolibarr", "gitea", "synapse"}:
        raise HTTPException(status_code=404, detail="Unknown integration")
    health = _runtime().health()
    if integration_id == "synapse":
        return health["synapse"]
    return health[integration_id]


@router.post("/integrations/{integration_id}/discover")
async def discover_integration(
    integration_id: str,
    req: DiscoverRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if integration_id not in {"dolibarr", "gitea"}:
        raise HTTPException(status_code=404, detail="Unknown integration")
    settings = get_settings()
    cli = SynapseCLI(settings.synapse)
    if not cli.available:
        raise HTTPException(
            status_code=409,
            detail="Synapse CLI is not installed. Install @2ndbrainlabs-ai/synapse-cli or set SYNAPSE_CLI_PATH.",
        )
    project_dir = (
        settings.synapse.dolibarr_project_dir if integration_id == "dolibarr" else settings.synapse.gitea_project_dir
    )
    base_url = req.base_url or _adapter_url(integration_id)
    server_name = req.server_name or f"nexus-{integration_id}"
    try:
        result = await asyncio.to_thread(
            cli.build,
            integration_id=integration_id,
            project_dir=project_dir,
            mode=req.mode,
            server_name=server_name,
            base_url=base_url,
            query=req.query,
            endpoints=req.endpoints,
            discover=req.discover,
            local=req.local,
        )
    except SynapseCLIError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_audit(
        user["username"],
        user["role"],
        "synapse.discover",
        integration_id,
        result["status"],
        {
            "build_id": result["build_id"],
            "tool_count": result["tool_count"],
            "build_succeeded": result.get("build_succeeded"),
            "mcp_ready": result.get("mcp_ready"),
        },
    )
    _runtime().invalidate_registry()
    return result


@router.get("/integrations/{integration_id}/mcp/server")
def mcp_server(integration_id: str) -> Dict[str, Any]:
    """Describe the Synapse MCP server currently backing an integration."""
    if integration_id not in {"dolibarr", "gitea"}:
        raise HTTPException(status_code=404, detail="Unknown integration")
    latest = repository.get_latest_build(integration_id)
    spec = _runtime().mcp_server_spec(integration_id)
    return {
        "integration_id": integration_id,
        "available": spec is not None,
        "transport": spec.transport if spec else None,
        "server_id": spec.server_id if spec else None,
        "server": spec.label if spec else None,
        "build_id": latest.get("build_id") if latest else None,
        "status": latest.get("status") if latest else None,
        "tools": [
            tool["name"]
            for tool in repository.list_generated_tools(latest["build_id"]) if latest
        ],
    }


@router.post("/integrations/{integration_id}/mcp/refresh")
def refresh_mcp(
    integration_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    latest = repository.get_latest_build(integration_id)
    if not latest or latest.get("status") != "SUCCEEDED":
        raise HTTPException(
            status_code=409,
            detail="No successful Synapse build is recorded for this integration.",
        )
    spec = _mcp_spec(integration_id)
    hub = get_hub()
    # Invalidate the persistent session first: the server contract may have
    # changed and a cached ClientSession would keep serving the old tools.
    hub.restart(spec)
    try:
        tools = hub.list_tools(spec)
    except MCPHubError as exc:
        repository.mark_build_mcp_error(latest["build_id"], str(exc))
        _runtime().invalidate_registry()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    repository.record_generated_tools(latest["build_id"], spec.label, tools)
    from ..orchestration.capabilities import known_capability_ids

    adoption = repository.adopt_capabilities(
        integration_id=integration_id,
        build_id=latest["build_id"],
        tools=tools,
        provenance="synapse_hosted_mcp" if spec.is_hosted else "mcp_stdio_tool",
        known_capability_ids=known_capability_ids(),
        reviewer=user["username"],
    )
    _runtime().invalidate_registry()
    record_audit(
        user["username"],
        user["role"],
        "mcp.refreshed",
        integration_id,
        "SUCCESS",
        {
            "tools": len(tools),
            "transport": spec.transport,
            "server": spec.label,
            "registry_version": adoption["registry_version"],
            "new_pending_review": adoption["disabled"],
        },
    )
    return {
        "integration_id": integration_id,
        "transport": spec.transport,
        "server_id": spec.server_id,
        "server": spec.label,
        "tools": tools,
        "count": len(tools),
        "capability_adoption": adoption,
    }


@router.post("/integrations/{integration_id}/mcp/call")
def call_mcp_tool(
    integration_id: str,
    req: ToolCallRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    spec = _mcp_spec(integration_id)
    hub = get_hub()
    started = time.perf_counter()
    try:
        result = hub.call_tool(spec, req.tool, req.arguments)
    except MCPHubError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    latency = round((time.perf_counter() - started) * 1000, 1)
    record_audit(
        user["username"],
        user["role"],
        "mcp.tool_called",
        f"{integration_id}:{req.tool}",
        "ERROR" if result.get("isError") else "SUCCESS",
        {"latency_ms": latency, "arguments": req.arguments, "transport": spec.transport},
    )
    return {
        "integration_id": integration_id,
        "tool": req.tool,
        "transport": spec.transport,
        "server_id": spec.server_id,
        "result": result,
        "latency_ms": latency,
    }


# ------------------------------------------------------------------- operations
@router.get("/exceptions")
def exceptions(limit: int = Query(50, ge=1, le=200)) -> Dict[str, Any]:
    rt = _runtime()
    settings = get_settings()
    items: List[Dict[str, Any]] = []
    notes: List[str] = []
    if settings.dolibarr.read_configured:
        try:
            dol = rt.dolibarr_read()
            for product in dol.list_products(limit=min(limit, 200)):
                reorder = float(product.get("reorder_level") or 0)
                actual = float(product.get("stock") or 0)
                if reorder > 0 and actual <= reorder:
                    items.append(
                        {
                            "exception_id": f"EXC-STOCK-{product.get('id')}",
                            "source": "dolibarr",
                            "kind": "LOW_STOCK",
                            "severity": "HIGH" if actual <= 0 else "MEDIUM",
                            "record": product.get("ref"),
                            "detail": f"stock {actual:g} <= reorder {reorder:g} for {product.get('label') or product.get('ref')}",
                            "updated_at": product.get("updated_at"),
                        }
                    )
            for order in dol.list_sales_orders(limit=min(limit, 100)):
                if order.get("status") in {"DRAFT", "VALIDATED"}:
                    items.append(
                        {
                            "exception_id": f"EXC-ORDER-{order.get('id')}",
                            "source": "dolibarr",
                            "kind": "OPEN_SALES_ORDER",
                            "severity": "MEDIUM",
                            "record": order.get("ref"),
                            "detail": f"{order.get('status')} order for {order.get('customer_name') or order.get('customer_id')}",
                            "updated_at": order.get("updated_at"),
                        }
                    )
        except Exception as exc:
            notes.append(f"Dolibarr exception scan failed: {exc}")
    else:
        notes.append("Dolibarr is not configured.")

    if settings.gitea.read_configured:
        try:
            gitea = rt.gitea_read()
            assert gitea is not None
            for issue in gitea.list_issues(state="open", limit=min(limit, 50)):
                labels = [str(label).lower() for label in issue.get("labels") or []]
                if any("high" in label or "urgent" in label for label in labels):
                    items.append(
                        {
                            "exception_id": f"EXC-ISSUE-{issue.get('number')}",
                            "source": "gitea",
                            "kind": "HIGH_PRIORITY_OPEN_ISSUE",
                            "severity": "HIGH",
                            "record": str(issue.get("number")),
                            "detail": f"{issue.get('title')} (labels {', '.join(issue.get('labels') or [])})",
                            "updated_at": issue.get("updated_at"),
                        }
                    )
        except Exception as exc:
            notes.append(f"Gitea exception scan failed: {exc}")
    else:
        notes.append("Gitea is not configured.")

    items.sort(key=lambda item: (item["severity"] != "HIGH", item["source"]))
    return {"exceptions": items[:limit], "count": len(items[:limit]), "notes": notes}


@router.get("/customers/search")
def search_customers(q: str = Query(..., min_length=1), limit: int = Query(10, ge=1, le=50)) -> Dict[str, Any]:
    settings = get_settings()
    if not settings.dolibarr.read_configured:
        raise HTTPException(status_code=409, detail="Dolibarr is not configured.")
    try:
        rows = _runtime().dolibarr_read().list_customers(search=q, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"customers": rows, "count": len(rows)}


@router.get("/customers/{customer_id}/360")
async def customer_360(
    customer_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    _require_live()
    rt = _runtime()
    settings = get_settings()
    strict = settings.investigation_mode == "strict_synapse"
    if strict:
        registry = rt.registry()
        try:
            customer = (await registry.invoke("dolibarr.get_customer", {"customer_id": customer_id})).data
            orders = (
                await registry.invoke(
                    "dolibarr.list_sales_orders",
                    {"customer_id": customer_id, "limit": 25},
                )
            ).data
        except CapabilityError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if not isinstance(customer, dict):
            raise HTTPException(status_code=404, detail=f"Dolibarr customer {customer_id} was not returned.")
        reader = CapabilityReader(registry)
        gitea_reader = reader if registry.get("gitea.list_issues") else None
        resolution = entity_resolution.resolve_customer(
            reader, gitea_reader, customer_id=customer_id
        )
        source = "synapse"
    else:
        dol = rt.dolibarr_read()
        gitea = rt.gitea_read()
        try:
            customer = dol.get_customer(customer_id)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Dolibarr customer not found: {exc}") from exc
        orders = dol.list_sales_orders(customer_id=customer_id, limit=25)
        resolution = entity_resolution.resolve_customer(dol, gitea, customer_id=customer_id)
        source = "direct_adapter"
    issues = resolution.issues
    record_audit(
        user["username"],
        user["role"],
        "customer360.viewed",
        customer_id,
        "SUCCESS",
        {"read_mode": source},
    )
    return {
        "customer": customer,
        "orders": orders,
        "issues": issues,
        "resolution": resolution.to_dict(),
        "provenance": {
            "source": source,
            "customer": "synapse:dolibarr.get_customer" if strict else "dolibarr:/api/index.php/thirdparties/{id}",
            "orders": "synapse:dolibarr.list_sales_orders" if strict else "dolibarr:/api/index.php/orders",
            "issues": "synapse:gitea.list_issues" if strict else "gitea:/api/v1/repos/{owner}/{repo}/issues",
        },
    }


# -------------------------------------------------------------------- benchmark
@router.post("/benchmark")
async def benchmark(req: BenchmarkRequest) -> Dict[str, Any]:
    """Measure direct HTTP against the generated MCP tool on the same work.

    No numbers are synthesised: if the MCP path is unavailable the response says
    so and reports only the direct measurement.
    """
    _require_live()
    rt = _runtime()
    registry = rt.registry()
    if req.capability not in registry.ids():
        raise HTTPException(status_code=404, detail=f"Unknown capability '{req.capability}'")

    direct_started = time.perf_counter()
    try:
        direct_result = await registry.invoke(req.capability, req.arguments)
        direct_ms = round((time.perf_counter() - direct_started) * 1000, 1)
        direct = {
            "status": "OK",
            "latency_ms": direct_ms,
            "payload_bytes": len(json.dumps(direct_result.data, default=str)),
            "calls": 1,
            "record_type": direct_result.record_type,
        }
    except Exception as exc:
        direct = {"status": "FAILED", "error": str(exc), "calls": 1}

    integration_id = req.capability.split(".")[0]
    latest = repository.get_latest_build(integration_id)
    mcp: Dict[str, Any]
    if not latest or latest.get("status") != "SUCCEEDED":
        mcp = {"status": "BLOCKED", "reason": "No successful Synapse build for this integration."}
    else:
        tools = repository.list_generated_tools(latest["build_id"])
        tool = _match_tool(req.capability, tools)
        spec = rt.mcp_server_spec(integration_id)
        if spec is None:
            mcp = {"status": "BLOCKED", "reason": "No Synapse MCP server is available for this integration."}
        elif not tool:
            mcp = {
                "status": "BLOCKED",
                "reason": "The recorded Synapse server has no tool matching this capability.",
                "available_tools": [t["name"] for t in tools],
            }
        else:
            started = time.perf_counter()
            try:
                result = await asyncio.to_thread(
                    get_hub().call_tool,
                    spec,
                    tool["name"],
                    req.arguments,
                )
                mcp = {
                    "status": "OK",
                    "transport": spec.transport,
                    "server_id": spec.server_id,
                    "latency_ms": round((time.perf_counter() - started) * 1000, 1),
                    "payload_bytes": len(json.dumps(result, default=str)),
                    "calls": 1,
                    "tool": tool["name"],
                    "is_error": result.get("isError", False),
                }
            except MCPHubError as exc:
                mcp = {"status": "FAILED", "error": str(exc), "tool": tool["name"]}
    return {"capability": req.capability, "arguments": req.arguments, "direct_http": direct, "synapse_mcp": mcp}


def _match_tool(capability_id: str, tools: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    action, _, subject = capability_id.partition(".")
    subject = subject.replace("_", "").replace(".", "")
    for tool in tools:
        name = str(tool.get("name", "")).lower().replace("_", "")
        if subject and subject in name:
            return tool
    return None


# ---------------------------------------------------------------- observability
@router.get("/observability")
def observability() -> Dict[str, Any]:
    conn = get_conn()
    errors = conn.execute(
        "SELECT * FROM investigation_steps WHERE status = 'FAILED' ORDER BY created_at DESC LIMIT 25"
    ).fetchall()
    events = conn.execute(
        "SELECT * FROM investigation_events ORDER BY timestamp DESC, sequence DESC LIMIT 100"
    ).fetchall()
    audits = conn.execute("SELECT * FROM audit_events ORDER BY timestamp DESC LIMIT 50").fetchall()
    conn.close()
    return {
        "model_invocations": repository.list_model_invocations(limit=50),
        "failed_steps": [dict(r) for r in errors],
        "events": [
            {
                "event_id": row["event_id"],
                "investigation_id": row["investigation_id"],
                "sequence": row["sequence"],
                "type": row["event_type"],
                "timestamp": row["timestamp"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in events
        ],
        "audit": [
            {
                "audit_id": row["audit_id"],
                "actor": row["actor"],
                "actor_role": row["actor_role"],
                "action": row["action"],
                "resource": row["resource"],
                "outcome": row["outcome"],
                "timestamp": row["timestamp"],
                "details": json.loads(row["details_json"]),
            }
            for row in audits
        ],
        "integration_health": repository.list_integration_health(),
    }
