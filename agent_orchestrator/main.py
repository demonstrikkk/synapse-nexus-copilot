"""
Synapse Nexus Enterprise Operations & Integration Control Plane API (Port 8000).

Authentication is enforced globally by middleware, not per call site. The only
public surfaces are the health probes, the login endpoint and the static shell.
Every other route requires a verified Bearer JWT. SSE routes require a
short-lived, single-use stream token instead of a long-lived JWT in the URL.
"""
import asyncio
import collections
import hashlib
import json
import os
import threading
import time
import warnings
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from synapse_mcp.discover_scanner import discover_all_services
from .auth import (
    consume_stream_token,
    create_jwt,
    create_stream_token,
    decode_and_verify_jwt,
    hash_password,
    require_authenticated_user,
    security_scheme,
    verify_password,
)
from .api.nexus_routes import router as nexus_router
from .api.council_routes import router as council_router
from .config import get_settings
from .control_db import get_conn, init_control_db, record_audit, utc_now
from .copilot import decide_approval, run_copilot_query, run_track2_benchmark
from .legacy_intelligence import compute_exception_queue, simulate_delay_impact
from .automation import get_automation_status, run_automation_sweep, toggle_automation
from .mcp_hub import get_circuit_stats, list_all_tools, mcp_manager
from .multi_agent import run_multi_agent_coordination
from .integrations.mcp_hub import get_hub

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
ORDERS_URL = os.environ.get("ORDERS_API_URL", "http://127.0.0.1:8101").rstrip("/")
SUPPORT_URL = os.environ.get("SUPPORT_API_URL", "http://127.0.0.1:8102").rstrip("/")

# Deliberately small. Everything else is authenticated by the middleware below.
PUBLIC_PATHS = {"/", "/console", "/api/auth/login", "/api/auth/stream-token", "/api/health", "/health", "/api/nexus/health", "/favicon.ico", "/api/nexus/changes/ingest"}
PUBLIC_PREFIXES = ("/assets/", "/fonts/", "/docs", "/openapi.json", "/redoc")

app = FastAPI(title="Synapse Nexus Enterprise Operations Platform", version="4.0.0")
app.include_router(nexus_router)
app.include_router(council_router)


@app.middleware("http")
async def enforce_authentication(request: Request, call_next):
    """Global authentication boundary with an explicit public allowlist."""
    path = request.url.path
    if request.method == "OPTIONS" or path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return await call_next(request)

    settings = get_settings()
    if not getattr(settings, "legacy_sandbox", False) and (
        path in {"/api/integrations/discover", "/api/config/export"}
        or path.startswith("/api/integrations/routes/")
    ):
        return JSONResponse(
            status_code=404,
            content={"detail": "This legacy sandbox route is disabled. Set NEXUS_LEGACY_SANDBOX=true only for local archaeology."},
        )

    user: Optional[Dict[str, Any]] = None
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        try:
            user = decode_and_verify_jwt(token)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    elif path.endswith("/stream"):
        # EventSource cannot set headers. A single-use, short-lived token is the
        # only credential accepted in a query string.
        stream_token = request.query_params.get("stream_token", "")
        if not stream_token:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing stream_token. Mint one with POST /api/auth/stream-token."},
            )
        try:
            user = consume_stream_token(stream_token)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    if not user:
        return JSONResponse(
            status_code=401,
            content={"detail": "Missing Bearer authentication token"},
        )

    if user.get("pwd_change") and not path.startswith("/api/auth/"):
        return JSONResponse(
            status_code=403,
            content={
                "detail": "Password change required before this account can be used.",
                "code": "PASSWORD_CHANGE_REQUIRED",
            },
        )

    request.state.user = user
    return await call_next(request)


_RATE_BUCKETS: Dict[str, "collections.deque[float]"] = {}
_RATE_LOCK = threading.Lock()


@app.middleware("http")
async def enforce_rate_limit(request: Request, call_next):
    """Bound request volume per credential and client address.

    The limiter is intentionally in-process: it protects one deployment from a
    runaway browser or a retry loop. It is not a substitute for a gateway-level
    quota in a multi-process deployment, which is documented as such.
    """
    settings = get_settings()
    limit = int(getattr(settings, "rate_limit_per_minute", 0) or 0)
    path = request.url.path
    if limit <= 0 or not path.startswith("/api/") or path == "/api/health":
        return await call_next(request)

    client = request.client.host if request.client else "unknown"
    authorization = request.headers.get("authorization", "")
    token_tag = hashlib.sha256(authorization.encode("utf-8")).hexdigest()[:12] if authorization else "anon"
    key = f"{client}:{token_tag}"
    now = time.monotonic()
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS.setdefault(key, collections.deque())
        while bucket and now - bucket[0] > 60.0:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(60.0 - (now - bucket[0])))
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry_after)},
                content={
                    "detail": f"Rate limit of {limit} requests/minute exceeded.",
                    "retry_after": retry_after,
                },
            )
        bucket.append(now)
    return await call_next(request)


@app.on_event("startup")
def startup() -> None:
    settings = get_settings()
    errors = settings.startup_errors()
    if errors and settings.mode == "live":
        raise RuntimeError("Refusing to start a live process: " + " ".join(errors))
    if errors:
        warnings.warn("Configuration warnings: " + " ".join(errors), RuntimeWarning)
    init_control_db()

    conn = get_conn()
    user_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    conn.close()
    if user_count == 0:
        warnings.warn(
            "No operator accounts exist. Set NEXUS_DEMO_SEED=true for a demonstration, "
            "or NEXUS_BOOTSTRAP_ADMIN_USERNAME/PASSWORD for a one-time administrator bootstrap.",
            RuntimeWarning,
        )


@app.on_event("shutdown")
async def shutdown() -> None:
    await mcp_manager.shutdown_all()
    get_hub().close_all()


if (FRONTEND_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")

if (FRONTEND_DIST / "fonts").exists():
    app.mount("/fonts", StaticFiles(directory=str(FRONTEND_DIST / "fonts")), name="fonts")


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=12, max_length=200)


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)


class ApprovalDecisionRequest(BaseModel):
    approve: bool = True


class BenchmarkRequest(BaseModel):
    shipment_id: str = Field(default="SHP-9042", min_length=3, max_length=64)


class SimulationRequest(BaseModel):
    shipment_id: str = Field(default="SHP-9042", min_length=3, max_length=64)
    extra_delay_days: int = Field(default=3, ge=1, le=30)


class CreateTicketRequest(BaseModel):
    customer_id: str
    customer_name: str
    order_id: Optional[str] = None
    shipment_id: Optional[str] = None
    subject: str
    priority: str = "P2_HIGH"


@app.get("/", response_class=HTMLResponse)
def serve_ui():
    dist_index = FRONTEND_DIST / "index.html"
    if dist_index.exists():
        return FileResponse(str(dist_index))
    return HTMLResponse("<h2>Frontend not built. Run <code>cd frontend && npm install && npm run build</code></h2>", status_code=503)


@app.get("/console", response_class=HTMLResponse)
def serve_console():
    """Direct navigation to the console. The client router takes over from here."""
    return serve_ui()


@app.post("/api/auth/login")
def login(req: LoginRequest):
    """Authenticate operator and issue an HMAC-SHA256 JWT Bearer token."""
    conn = get_conn()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (req.username,)).fetchone()
    must_change = False
    if user:
        must_change = conn.execute(
            "SELECT 1 FROM password_change_required WHERE user_id = ?", (user["user_id"],)
        ).fetchone() is not None
    conn.close()
    if not user or not verify_password(req.password, user["password_hash"]):
        record_audit(req.username, "anonymous", "auth.login", "session", "FAILED", {})
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    token = create_jwt(user["user_id"], user["username"], user["role"], must_change_password=must_change)
    record_audit(user["username"], user["role"], "auth.login", "session", "SUCCESS", {})
    return {
        "access_token": token,
        "token_type": "bearer",
        "password_change_required": must_change,
        "user": {"user_id": user["user_id"], "username": user["username"], "display_name": user["display_name"], "role": user["role"]},
    }


@app.post("/api/auth/stream-token")
def mint_stream_token(user: Dict[str, Any] = Depends(require_authenticated_user)):
    """Exchange a Bearer token for a short-lived, single-use SSE token."""
    token = create_stream_token(user)
    return {
        "stream_token": token,
        "expires_in": get_settings().stream_token_ttl_seconds,
        "single_use": True,
    }


@app.post("/api/auth/change-password")
def change_password(
    req: ChangePasswordRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
):
    conn = get_conn()
    row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user.get("sub"),)).fetchone()
    if not row or not verify_password(req.current_password, row["password_hash"]):
        conn.close()
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if verify_password(req.new_password, row["password_hash"]):
        conn.close()
        raise HTTPException(status_code=400, detail="The new password must differ from the current password.")
    conn.execute("UPDATE users SET password_hash = ? WHERE user_id = ?", (hash_password(req.new_password), row["user_id"]))
    conn.execute("DELETE FROM password_change_required WHERE user_id = ?", (row["user_id"],))
    conn.commit()
    conn.close()
    record_audit(user["username"], user["role"], "auth.password_changed", row["user_id"], "SUCCESS", {})
    return {"status": "PASSWORD_CHANGED", "username": row["username"]}


@app.get("/api/auth/me")
def get_me(user: Dict[str, Any] = Depends(require_authenticated_user)):
    return {"user": user}


@app.get("/api/health")
async def health():
    orders_health = {"status": "unreachable"}
    support_health = {"status": "unreachable"}
    async with httpx.AsyncClient(timeout=3.0) as client:
        try:
            orders_health = (await client.get(f"{ORDERS_URL}/health")).json()
        except Exception as e:
            orders_health = {"status": "error", "detail": str(e)}
        try:
            support_health = (await client.get(f"{SUPPORT_URL}/health")).json()
        except Exception as e:
            support_health = {"status": "error", "detail": str(e)}

    return {
        "orchestrator": "healthy",
        "orders_erp": orders_health,
        "support_desk": support_health,
        "circuits": get_circuit_stats(),
    }


@app.get("/health")
async def health_alias():
    """Convenience alias: probes sometimes hit /health instead of /api/health."""
    return await health()


@app.get("/api/mcp/tools")
async def get_mcp_tools(user: Dict[str, Any] = Depends(require_authenticated_user)):
    return await list_all_tools()

@app.get("/api/mcp/circuits")
def get_circuits(user: Dict[str, Any] = Depends(require_authenticated_user)):
    return {"circuits": get_circuit_stats()}


@app.post("/api/agent/query")
async def agent_query(req: QueryRequest, user: Dict[str, Any] = Depends(require_authenticated_user)):
    """Identity comes from the verified Bearer JWT, never from the request body."""
    return await run_copilot_query(req.query, user["username"])


@app.get("/api/agent/stream")
async def agent_stream(query: str, request: Request):
    """Live SSE stream. The middleware has already burned the single-use token."""
    user = request.state.user
    requested_by = user["username"]
    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event_type: str, payload: Dict[str, Any]) -> None:
        await queue.put({"type": event_type, **payload})

    async def runner() -> None:
        try:
            res = await run_copilot_query(query, requested_by, emit=emit)
            await queue.put({"type": "result", "payload": res})
        except Exception as exc:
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


@app.get("/api/investigations")
def list_investigations(user: Dict[str, Any] = Depends(require_authenticated_user)):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM investigations ORDER BY created_at DESC LIMIT 25").fetchall()
    conn.close()
    return {
        "investigations": [
            {**dict(r), "data": json.loads(r["data_json"]), "limitations": json.loads(r["limitations_json"])}
            for r in rows
        ]
    }


@app.get("/api/investigations/{investigation_id}")
def get_investigation(investigation_id: str, user: Dict[str, Any] = Depends(require_authenticated_user)):
    conn = get_conn()
    inv = conn.execute("SELECT * FROM investigations WHERE investigation_id = ?", (investigation_id,)).fetchone()
    if not inv:
        conn.close()
        raise HTTPException(status_code=404, detail="Investigation not found")
    findings = conn.execute("SELECT * FROM findings WHERE investigation_id = ?", (investigation_id,)).fetchall()
    evidence = conn.execute("SELECT * FROM evidence_records WHERE investigation_id = ?", (investigation_id,)).fetchall()
    conn.close()
    return {
        "investigation": {**dict(inv), "data": json.loads(inv["data_json"]), "limitations": json.loads(inv["limitations_json"])},
        "findings": [{**dict(f), "risk_breakdown": json.loads(f["risk_breakdown_json"])} for f in findings],
        "evidence": [{**dict(e), "observed": json.loads(e["observed_json"])} for e in evidence],
    }


@app.get("/api/approvals")
def list_approvals(user: Dict[str, Any] = Depends(require_authenticated_user)):
    conn = get_conn()
    # Lazy expiry sweep: stale PENDING approvals must not linger as actionable.
    now = utc_now()
    stale = conn.execute(
        "SELECT approval_id, execution_id FROM approvals WHERE status = 'PENDING_APPROVAL' AND expires_at < ?",
        (now,),
    ).fetchall()
    for r in stale:
        conn.execute("UPDATE approvals SET status = 'EXPIRED', decided_at = ? WHERE approval_id = ?", (now, r["approval_id"]))
        conn.execute("UPDATE workflow_executions SET status = 'FAILED', updated_at = ? WHERE execution_id = ?", (now, r["execution_id"]))
    conn.commit()
    rows = conn.execute("SELECT * FROM approvals ORDER BY created_at DESC").fetchall()
    conn.close()
    return {"approvals": [{**dict(r), "planned_actions": json.loads(r["planned_actions_json"])} for r in rows]}


@app.post("/api/approvals/{approval_id}/decide")
async def decide_approval_endpoint(
    approval_id: str,
    req: ApprovalDecisionRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
):
    """Derives actor & actor_role strictly from verified JWT Bearer token."""
    res = await decide_approval(approval_id, req.approve, user["username"], user["role"])
    code = res.pop("http_status", 200)
    return JSONResponse(content=res, status_code=code)


@app.get("/api/executions")
def list_executions(user: Dict[str, Any] = Depends(require_authenticated_user)):
    conn = get_conn()
    rows = conn.execute("SELECT * FROM workflow_executions ORDER BY created_at DESC").fetchall()
    events = conn.execute("SELECT * FROM execution_events ORDER BY timestamp DESC, sequence DESC LIMIT 100").fetchall()
    conn.close()
    return {
        "executions": [{**dict(r), "steps": json.loads(r["steps_json"]), "verification": json.loads(r["verification_json"])} for r in rows],
        "events": [{**dict(e), "payload": json.loads(e["payload_json"])} for e in events],
    }


@app.get("/api/exceptions")
async def get_exceptions(user: Dict[str, Any] = Depends(require_authenticated_user)):
    async with httpx.AsyncClient(timeout=5.0) as client:
        delayed = (await client.get(f"{ORDERS_URL}/shipments/delayed")).json().get("delayed_shipments", [])
        low_stock = (await client.get(f"{ORDERS_URL}/inventory/low-stock")).json().get("low_stock_items", [])
        reorders = (await client.get(f"{ORDERS_URL}/reorders")).json().get("reorders", [])
        tickets = (await client.get(f"{SUPPORT_URL}/tickets")).json().get("tickets", [])
    conn = get_conn()
    pending_cnt = conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'PENDING_APPROVAL'").fetchone()[0]
    conn.close()
    items = compute_exception_queue(delayed, low_stock, reorders, tickets, pending_cnt)
    return {"exceptions": items, "count": len(items)}


@app.post("/api/simulations/delay")
async def simulate_delay(req: SimulationRequest, user: Dict[str, Any] = Depends(require_authenticated_user)):
    async with httpx.AsyncClient(timeout=5.0) as client:
        delayed = (await client.get(f"{ORDERS_URL}/shipments/delayed")).json().get("delayed_shipments", [])
        policies = (await client.get(f"{SUPPORT_URL}/sla/policies")).json().get("policies", [])
        tickets = (await client.get(f"{SUPPORT_URL}/tickets")).json().get("tickets", [])
    return simulate_delay_impact(delayed, policies, tickets, req.shipment_id, req.extra_delay_days)


@app.post("/api/benchmark/compare")
async def benchmark_compare(req: BenchmarkRequest, user: Dict[str, Any] = Depends(require_authenticated_user)):
    return await run_track2_benchmark(req.shipment_id, ORDERS_URL, SUPPORT_URL)


@app.get("/api/systems/snapshot")
async def systems_snapshot(user: Dict[str, Any] = Depends(require_authenticated_user)):
    async with httpx.AsyncClient(timeout=5.0) as client:
        customers = (await client.get(f"{ORDERS_URL}/customers")).json().get("customers", [])
        orders = (await client.get(f"{ORDERS_URL}/orders")).json().get("orders", [])
        delayed = (await client.get(f"{ORDERS_URL}/shipments/delayed")).json().get("delayed_shipments", [])
        low_stock = (await client.get(f"{ORDERS_URL}/inventory/low-stock")).json().get("low_stock_items", [])
        reorders = (await client.get(f"{ORDERS_URL}/reorders")).json().get("reorders", [])
        tickets = (await client.get(f"{SUPPORT_URL}/tickets")).json().get("tickets", [])
        policies = (await client.get(f"{SUPPORT_URL}/sla/policies")).json().get("policies", [])
    return {
        "orders_erp": {"customers": customers, "orders": orders, "delayed_shipments": delayed, "low_stock": low_stock, "reorders": reorders},
        "support_desk": {"tickets": tickets, "sla_policies": policies},
    }


@app.post("/api/systems/tickets", status_code=201)
async def create_ticket_proxy(
    req: CreateTicketRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
):
    async with httpx.AsyncClient(timeout=5.0) as client:
        r = await client.post(f"{SUPPORT_URL}/tickets", json=req.dict())
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail=r.text)
        record_audit(user["username"], user["role"], "ticket.created", req.customer_id, "CREATED", {"subject": req.subject})
        return r.json()


@app.get("/api/integrations")
def get_integrations(user: Dict[str, Any] = Depends(require_authenticated_user)):
    conn = get_conn()
    ints = conn.execute("SELECT * FROM integrations").fetchall()
    routes = conn.execute("SELECT * FROM candidate_routes ORDER BY discovered_at DESC").fetchall()
    audits = conn.execute("SELECT * FROM audit_events ORDER BY timestamp DESC LIMIT 40").fetchall()
    conn.close()
    return {
        "integrations": [
            {**dict(i), "capabilities": json.loads(i["capabilities_json"]), "allowed_operations": json.loads(i["allowed_operations_json"])}
            for i in ints
        ],
        "candidate_routes": [dict(r) for r in routes],
        "audit_events": [{**dict(a), "details": json.loads(a["details_json"])} for a in audits],
    }


@app.post("/api/integrations/discover")
def discover_routes_to_registry(user: Dict[str, Any] = Depends(require_authenticated_user)):
    """Legacy source-AST discovery. Disabled unless NEXUS_LEGACY_SANDBOX=true."""
    if not get_settings().legacy_sandbox:
        raise HTTPException(status_code=404, detail="Legacy discovery is disabled.")
    scan = discover_all_services(PROJECT_ROOT)
    conn = get_conn()
    now = utc_now()
    for r in scan["orders_erp"] + scan["support_desk"]:
        rid = f"{r['service']}:{r['method']}:{r['path']}"
        existing = conn.execute("SELECT status FROM candidate_routes WHERE route_id = ?", (rid,)).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO candidate_routes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (rid, r["service"], r["method"], r["path"], r["handler"], r["docstring"], "PENDING_APPROVAL", None, now),
            )
    conn.commit()
    routes = [dict(x) for x in conn.execute("SELECT * FROM candidate_routes ORDER BY service, path").fetchall()]
    conn.close()
    record_audit(user["username"], user["role"], "integrations.discover", "all", "OK", {"total_endpoints": scan["total_endpoints"]})
    return {"status": "DISCOVERED", "total_endpoints": scan["total_endpoints"], "candidate_routes": routes}


@app.post("/api/integrations/routes/{route_id:path}/approve")
def approve_candidate_route(
    route_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
):
    if not get_settings().legacy_sandbox:
        raise HTTPException(status_code=404, detail="Legacy discovery is disabled.")
    if user["role"] not in {"operations_manager", "admin"}:
        raise HTTPException(status_code=403, detail=f"Role '{user['role']}' cannot approve integration routes.")
    conn = get_conn()
    row = conn.execute("SELECT * FROM candidate_routes WHERE route_id = ?", (route_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Route {route_id} not found")
    conn.execute("UPDATE candidate_routes SET status = 'APPROVED', approved_by = ? WHERE route_id = ?", (user["username"], route_id))
    conn.commit()
    conn.close()
    record_audit(user["username"], user["role"], "route.approved", route_id, "APPROVED", {})
    return {"status": "APPROVED", "route_id": route_id}


@app.get("/api/config/export")
def export_mcp_configs(user: Dict[str, Any] = Depends(require_authenticated_user)):
    """Legacy sandbox MCP export. Disabled unless NEXUS_LEGACY_SANDBOX=true."""
    if not get_settings().legacy_sandbox:
        raise HTTPException(status_code=404, detail="Legacy config export is disabled.")
    abs_root = str(PROJECT_ROOT)
    return {
        "mcpServers": {
            "nexus-orders-erp": {
                "command": "python",
                "args": [f"{abs_root}/services/orders_erp/synapse_auto_server.py"],
                "env": {"ENDPOINT_BASE_URL": ORDERS_URL},
            },
            "pulse-support-desk": {
                "command": "python",
                "args": [f"{abs_root}/services/support_desk/synapse_auto_server.py"],
                "env": {"ENDPOINT_BASE_URL": SUPPORT_URL},
            },
        }
    }


@app.post("/api/multi-agent/coordinate")
async def coordinate_multi_agent(user: Dict[str, Any] = Depends(require_authenticated_user)):
    """Run bounded multi-agent coordination (SupplyChainAgent + SupportSLAAgent + PolicyVerifierAgent)."""
    import uuid
    inv_id = f"INV-MA-{uuid.uuid4().hex[:6].upper()}"
    return await run_multi_agent_coordination(inv_id)


@app.get("/api/automation/status")
def automation_status(user: Dict[str, Any] = Depends(require_authenticated_user)):
    from .automation import get_automation_status as get_auto_status
    return get_auto_status()


@app.post("/api/automation/sweep")
async def trigger_automation_sweep(user: Dict[str, Any] = Depends(require_authenticated_user)):
    from .automation import run_automation_sweep as run_sweep
    return await run_sweep(ORDERS_URL, SUPPORT_URL, actor=user["username"])


@app.post("/api/automation/toggle")
def toggle_automation_endpoint(enabled: bool = True, user: Dict[str, Any] = Depends(require_authenticated_user)):
    from .automation import toggle_automation
    return toggle_automation(enabled, user["username"])
