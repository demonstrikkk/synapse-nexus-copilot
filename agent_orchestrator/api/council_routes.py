"""Council API — additive, opt-in.

Every route lives under ``/api/council`` and refuses with a truthful 409 when
``NEXUS_COUNCIL_ENABLED`` is not set. No existing route is touched, so the
verified investigation path keeps working whether the council is on or off.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..auth import require_authenticated_user
from ..config import get_settings
from ..control_db import record_audit
from ..runtime import get_runtime

router = APIRouter(prefix="/api/council", tags=["council"])

FORGE_APPROVER_ROLES = {"operations_manager", "admin"}


class RunRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)
    variant: Optional[str] = None


class ForgeRequest(BaseModel):
    capability: str = Field(..., min_length=2, max_length=120)
    reason: str = ""
    sample_arguments: Dict[str, Any] = Field(default_factory=dict)


class RejectRequest(BaseModel):
    reason: str = ""


def _require_council() -> None:
    if not get_settings().council.enabled:
        raise HTTPException(
            status_code=409,
            detail={
                "status": "DISABLED",
                "message": "The council pipeline is opt-in. Set NEXUS_COUNCIL_ENABLED=true to use /api/council/*.",
            },
        )


def _require_role(user: Dict[str, Any], allowed: set) -> None:
    if str(user.get("role") or "") not in allowed:
        raise HTTPException(
            status_code=403,
            detail={
                "status": "FORBIDDEN",
                "message": f"Role '{user.get('role')}' may not perform this action.",
                "allowed": sorted(allowed),
            },
        )


# ── discovery ───────────────────────────────────────────────────────────────
@router.get("/status")
def status() -> Dict[str, Any]:
    from ..council import AGENT_CARDS, list_variants
    from ..council.memory import list_forged_tools, list_runs
    from ..council.toolforge import catalogue_descriptors

    settings = get_settings()
    enabled = settings.council.enabled
    return {
        "enabled": enabled,
        "default_variant": settings.council.default_variant,
        "tool_forge": settings.council.allow_tool_forge,
        "variants": list_variants(),
        "agents": [card.model_dump() for card in AGENT_CARDS.values()],
        "forge_catalogue": catalogue_descriptors(),
        "forged_tools": list_forged_tools() if enabled else [],
        "recent_runs": list_runs(limit=10) if enabled else [],
        "model": {
            "provider": settings.llm.provider,
            "model": settings.llm.model,
            "fallback_provider": settings.llm_fallback.provider,
            "fallback_model": settings.llm_fallback.model,
            "semantic": settings.sie.enabled,
        },
    }


@router.get("/variants")
def variants() -> Dict[str, Any]:
    from ..council import list_variants

    return {"variants": list_variants(), "default": get_settings().council.default_variant}


@router.get("/agents")
def agents() -> Dict[str, Any]:
    from ..council import AGENT_CARDS

    return {
        "protocol": "nexus-a2a/1",
        "agents": [card.model_dump() for card in AGENT_CARDS.values()],
    }


@router.get("/agents/{name}")
def agent_card(name: str) -> Dict[str, Any]:
    from ..council import AGENT_CARDS

    card = AGENT_CARDS.get(name)
    if card is None:
        raise HTTPException(status_code=404, detail=f"No agent card named '{name}'.")
    return card.model_dump()


# ── runs ────────────────────────────────────────────────────────────────────
@router.post("/runs")
async def create_run(
    req: RunRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    _require_council()
    settings = get_settings()
    variant = req.variant or settings.council.default_variant
    run_id = f"RUN-{uuid.uuid4().hex[:10].upper()}"
    try:
        result = await get_runtime().council().run(
            req.query,
            str(user.get("username") or "unknown"),
            variant=variant,
            run_id=run_id,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced truthfully, never faked
        raise HTTPException(
            status_code=502,
            detail={"status": "FAILED", "message": str(exc), "run_id": run_id},
        ) from exc
    record_audit(
        str(user.get("username") or "unknown"),
        str(user.get("role") or ""),
        "council.run",
        run_id,
        str(result.get("status") or ""),
        {"variant": variant},
    )
    return result


@router.get("/runs")
def list_runs(limit: int = Query(25, ge=1, le=200)) -> Dict[str, Any]:
    from ..council.memory import list_runs as _list

    return {"runs": _list(limit)}


@router.get("/runs/{run_id}")
def get_run(run_id: str) -> Dict[str, Any]:
    from ..council.memory import get_run as _get

    result = _get(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail=f"No council run '{run_id}'.")
    return result


@router.get("/runs/{run_id}/messages")
def get_run_messages(run_id: str) -> Dict[str, Any]:
    from ..council.memory import list_messages

    return {"run_id": run_id, "messages": list_messages(run_id)}


# ── tool forging ────────────────────────────────────────────────────────────
@router.get("/forge/catalogue")
def forge_catalogue() -> Dict[str, Any]:
    from ..council.toolforge import catalogue_descriptors

    return {"catalogue": catalogue_descriptors()}


@router.post("/forge")
def forge_tool(
    req: ForgeRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    from ..council.toolforge import FORGE_CATALOG, ForgeService

    _require_council()
    entry = FORGE_CATALOG.get(req.capability)
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={
                "status": "NOT_IN_CATALOGUE",
                "capability": req.capability,
                "available": sorted(FORGE_CATALOG),
            },
        )
    outcome = ForgeService(get_runtime().registry()).forge(
        entry.model_copy(update={"sample_arguments": req.sample_arguments or entry.sample_arguments}),
        requested_by=str(user.get("username") or "unknown"),
        reason=req.reason,
    )
    record_audit(
        str(user.get("username") or "unknown"),
        str(user.get("role") or ""),
        "council.forge",
        outcome.spec.name,
        outcome.status,
        {"capability": req.capability},
    )
    return {
        "spec": outcome.spec.model_dump(),
        "status": outcome.status,
        "validation": outcome.validation,
        "path": outcome.path,
    }


@router.post("/forge/{name}/approve")
def approve_forged_tool(
    name: str,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    from ..council.toolforge import ForgeService

    _require_council()
    _require_role(user, FORGE_APPROVER_ROLES)
    try:
        result = ForgeService(get_runtime().registry()).approve(
            name, str(user.get("username") or "unknown")
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    record_audit(
        str(user.get("username") or "unknown"),
        str(user.get("role") or ""),
        "council.forge.approve",
        name,
        "APPROVED",
        {},
    )
    return result


@router.post("/forge/{name}/reject")
def reject_forged_tool(
    name: str,
    req: RejectRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    from ..council.toolforge import ForgeService

    _require_council()
    _require_role(user, FORGE_APPROVER_ROLES)
    try:
        result = ForgeService(get_runtime().registry()).reject_tool(
            name, str(user.get("username") or "unknown"), req.reason
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return result
