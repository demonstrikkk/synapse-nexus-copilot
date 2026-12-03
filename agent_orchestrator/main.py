"""
Synapse Nexus Enterprise Operations & Integration Control Plane API (Port 8000).
"""
import asyncio
import json
import os
from pathlib import Path
from typing import Any, AsyncGenerator, Dict, Optional

import httpx
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from synapse_mcp.discover_scanner import discover_all_services
from .auth import (
    create_jwt,
    decode_and_verify_jwt,
    require_authenticated_user,
    security_scheme,
    verify_password,
)
from .api.nexus_routes import router as nexus_router
from .api.council_routes import router as council_router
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

app = FastAPI(title="Synapse Nexus Enterprise Operations Platform", version="4.0.0")
app.include_router(nexus_router)
app.include_router(council_router)


@app.on_event("startup")
def startup() -> None:
    init_control_db()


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
    conn.close()
    if not user or not verify_password(req.password, user["password_hash"]):
        record_audit(req.username, "anonymous", "auth.login", "session", "FAILED", {})
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    token = create_jwt(user["user_id"], user["username"], user["role"])
    record_audit(user["username"], user["role"], "auth.login", "session", "SUCCESS", {})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": user["user_id"], "username": user["username"], "display_name": user["display_name"], "role": user["role"]},
    }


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
async def get_mcp_tools():
    return await list_all_tools()

@app.get("/api/mcp/circuits")
def get_circuits():
    return {"circuits": get_circuit_stats()}


@app.post("/api/agent/query")
async def agent_query(req: QueryRequest, creds=Depends(security_scheme)):
    """Identity comes from the verified Bearer JWT when present, never from request body."""
    if creds and creds.credentials:
        user = decode_and_verify_jwt(creds.credentials)
        requested_by = user["username"]
    else:
        requested_by = "guest-analyst"
    return await run_copilot_query(req.query, requested_by)


@app.get("/api/agent/stream")
async def agent_stream(query: str, token: Optional[str] = None):
    """
    True event-driven live SSE streaming as each MCP tool & stage executes.
    EventSource cannot set headers, so the JWT may be passed as ?token=... and is
    verified server-side with the exact same HMAC verification path as Bearer auth.
    """
    requested_by = "guest-analyst"
    if token:
        user = decode_and_verify_jwt(token)  # raises 401 on invalid/expired token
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
def list_investigations():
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
def get_investigation(investigation_id: str):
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
def list_approvals():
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
def list_executions():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM workflow_executions ORDER BY created_at DESC").fetchall()
    events = conn.execute("SELECT * FROM execution_events ORDER BY timestamp DESC, sequence DESC LIMIT 100").fetchall()
    conn.close()
    return {
        "executions": [{**dict(r), "steps": json.loads(r["steps_json"]), "verification": json.loads(r["verification_json"])} for r in rows],
        "events": [{**dict(e), "payload": json.loads(e["payload_json"])} for e in events],
    }


@app.get("/api/exceptions")
async def get_exceptions():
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
async def simulate_delay(req: SimulationRequest):
    async with httpx.AsyncClient(timeout=5.0) as client:
        delayed = (await client.get(f"{ORDERS_URL}/shipments/delayed")).json().get("delayed_shipments", [])
        policies = (await client.get(f"{SUPPORT_URL}/sla/policies")).json().get("policies", [])
        tickets = (await client.get(f"{SUPPORT_URL}/tickets")).json().get("tickets", [])
    return simulate_delay_impact(delayed, policies, tickets, req.shipment_id, req.extra_delay_days)


@app.post("/api/benchmark/compare")
async def benchmark_compare(req: BenchmarkRequest):
    return await run_track2_benchmark(req.shipment_id, ORDERS_URL, SUPPORT_URL)


@app.get("/api/systems/snapshot")
async def systems_snapshot():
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
def get_integrations():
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
def discover_routes_to_registry():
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
    record_audit("system", "discovery", "integrations.discover", "all", "OK", {"total_endpoints": scan["total_endpoints"]})
    return {"status": "DISCOVERED", "total_endpoints": scan["total_endpoints"], "candidate_routes": routes}


@app.post("/api/integrations/routes/{route_id:path}/approve")
def approve_candidate_route(
    route_id: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
):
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
def export_mcp_configs():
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
            }
            ,
            "resolve-delayed-shipment-sla-plan": {
                "command": "python",
                "args": [f"{abs_root}/synapse_custom/resolve_delayed_shipment_sla_plan_server.py"],
                "env": {"ORDERS_API_URL": ORDERS_URL, "SUPPORT_API_URL": SUPPORT_URL},
            },
            "synapse-smart-workflows": {
                "command": "python",
                "args": [f"{abs_root}/synapse_mcp/smart_workflow_server.py"],
                "env": {"ORDERS_API_URL": ORDERS_URL, "SUPPORT_API_URL": SUPPORT_URL},
            },
        }
    }


@app.post("/api/multi-agent/coordinate")
async def coordinate_multi_agent():
    """Run bounded multi-agent coordination (SupplyChainAgent + SupportSLAAgent + PolicyVerifierAgent)."""
    import uuid
    inv_id = f"INV-MA-{uuid.uuid4().hex[:6].upper()}"
    return await run_multi_agent_coordination(inv_id)


@app.get("/api/automation/status")
def automation_status():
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
