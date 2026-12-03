"""Tool forging.

When a specialist needs a read the registry does not expose, the council can forge
it — but only from a reviewed catalogue of vendor-client methods that already
exist and are read-only. The forge then:

1. refuses if the method does not exist or the adapter already exposes the route;
2. writes a real FastAPI router to ``integrations/forged/``;
3. compiles it;
4. calls the method live against the vendor with the read credential and checks
   the response shape;
5. records it as ``VALIDATED`` and waits for a human to ``APPROVED`` it.

An approved tool becomes a registry capability at runtime, so the council can use
it on the next run. The generated file is also what a later ``synapse build``
would pick up. Nothing is fabricated: every forged tool wraps a real vendor call.
"""
from __future__ import annotations

import py_compile
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from pydantic import BaseModel, Field

from ..config import require_dolibarr_read, require_gitea_read
from ..integrations.dolibarr_client import DolibarrClient, DolibarrError
from ..integrations.gitea_client import GiteaClient, GiteaError
from ..orchestration.capabilities import Capability, CapabilityRegistry, ToolResult
from . import memory
from .types import ForgedToolSpec, ToolRequest

FORGED_DIR = Path(__file__).resolve().parents[2] / "integrations" / "forged"

_CLIENTS = {
    "dolibarr": (DolibarrClient, DolibarrError, require_dolibarr_read),
    "gitea": (GiteaClient, GiteaError, require_gitea_read),
}


class ForgeParam(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    type: str = "int"
    required: bool = True
    description: str = ""


class ForgeRequest(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{2,60}$")
    system: str
    title: str
    description: str
    client_method: str
    path: str
    result_key: str
    params: List[ForgeParam] = Field(default_factory=list)
    sample_arguments: Dict[str, Any] = Field(default_factory=dict)


# A reviewed catalogue. Each entry wraps a method that exists on the vendor
# client and is read-only. The council may only forge from this list.
FORGE_CATALOG: Dict[str, ForgeRequest] = {
    "dolibarr.supplier_prices": ForgeRequest(
        name="dolibarr_supplier_prices",
        system="dolibarr",
        title="Supplier prices for a product",
        description="Read the purchase prices Dolibarr holds for a product, per supplier.",
        client_method="product_suppliers",
        path="/supplier-prices/{product_id}",
        result_key="supplier_prices",
        params=[ForgeParam(name="product_id", type="int", description="Dolibarr product id")],
    ),
    "dolibarr.sales_order_lines": ForgeRequest(
        name="dolibarr_sales_order_lines",
        system="dolibarr",
        title="Sales order lines",
        description="Read the product lines of one Dolibarr sales order.",
        client_method="get_order_lines",
        path="/sales-orders/{order_id}/lines",
        result_key="lines",
        params=[ForgeParam(name="order_id", type="int", description="Dolibarr sales order id")],
    ),
    "gitea.repository_metadata": ForgeRequest(
        name="gitea_repository_metadata",
        system="gitea",
        title="Repository metadata",
        description="Read the issue-desk repository metadata, including open issue counts.",
        client_method="repository",
        path="/repository",
        result_key="repository",
        params=[],
    ),
}

_ALIASES = {
    "supplier_price": "dolibarr.supplier_prices",
    "supplier_prices": "dolibarr.supplier_prices",
    "purchase_price": "dolibarr.supplier_prices",
    "purchase_prices": "dolibarr.supplier_prices",
    "order_lines": "dolibarr.sales_order_lines",
    "sales_order_lines": "dolibarr.sales_order_lines",
    "line_items": "dolibarr.sales_order_lines",
    "repository": "gitea.repository_metadata",
    "repo_metadata": "gitea.repository_metadata",
    "repository_metadata": "gitea.repository_metadata",
}


def _normalise(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def match_request(request: ToolRequest) -> Optional[ForgeRequest]:
    """Map a specialist's missing capability to a catalogue entry, if one fits."""
    raw = _normalise(request.capability)
    for prefix in ("dolibarr_", "gitea_"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    if raw in _ALIASES:
        return FORGE_CATALOG[_ALIASES[raw]]
    for alias, key in _ALIASES.items():
        if alias in raw or raw in alias:
            return FORGE_CATALOG[key]
    return None


def _module_name(request: ForgeRequest) -> str:
    # The catalogue name already carries the system prefix (dolibarr_…, gitea_…).
    return request.name


def _function_name(request: ForgeRequest) -> str:
    return request.name


def render_module(request: ForgeRequest) -> str:
    client_cls, error_cls, require_fn = _CLIENTS[request.system]
    signature_parts: List[str] = []
    call_parts: List[str] = []
    for param in request.params:
        annotation = "int" if param.type == "int" else "str"
        default = "..." if param.required else '""' if annotation == "str" else "0"
        signature_parts.append(
            f'{param.name}: {annotation} = Query({default}, description="{param.description}")'
        )
        call_parts.append(param.name)
    signature = ", ".join(signature_parts)
    call = ", ".join(call_parts)
    if signature:
        signature = "\n    " + ",\n    ".join(signature_parts) + ",\n"
    return f'''"""Forged read-only capability: {request.title}

Generated by the Synapse Nexus council from a validated spec. Do not edit by hand;
re-forge from the council if the vendor surface changes.

System: {request.system}
Source: {client_cls.__name__}.{request.client_method}
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import APIRouter, HTTPException, Query  # noqa: E402

from agent_orchestrator.config import {require_fn.__name__}  # noqa: E402
from agent_orchestrator.integrations.{request.system}_client import (  # noqa: E402
    {client_cls.__name__},
    {error_cls.__name__},
)

router = APIRouter()


@router.get("{request.path}")
def {_function_name(request)}({signature}) -> dict:
    """{request.description}"""
    client = {client_cls.__name__}({require_fn.__name__}(), read_only=True)
    try:
        payload = client.{request.client_method}({call})
    except {error_cls.__name__} as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    rows = payload if isinstance(payload, list) else [payload]
    return {{"{request.result_key}": payload, "count": len(rows)}}
'''


@dataclass
class ForgeOutcome:
    spec: ForgedToolSpec
    status: str
    validation: Dict[str, Any]
    path: Optional[str] = None


class ForgeService:
    def __init__(self, registry: Optional[CapabilityRegistry] = None) -> None:
        self.registry = registry

    # ── forge ───────────────────────────────────────────────────────────────
    def forge(
        self,
        request: ForgeRequest,
        *,
        requested_by: str = "council",
        reason: str = "",
        write_file: bool = True,
    ) -> ForgeOutcome:
        spec = ForgedToolSpec(
            name=request.name,
            system=request.system,
            title=request.title,
            description=request.description,
            source_route=request.path,
            method="GET",
            input_schema={
                "type": "object",
                "properties": {
                    param.name: {"type": param.type, "description": param.description}
                    for param in request.params
                },
                "required": [p.name for p in request.params if p.required],
                "additionalProperties": False,
            },
            requested_by=requested_by,
            reason=reason or f"Requested by {requested_by}.",
        )

        validation: Dict[str, Any] = {}
        existing = memory.get_forged_tool(request.name)
        if existing and existing["status"] in {"VALIDATED", "APPROVED"}:
            return ForgeOutcome(
                spec=ForgedToolSpec(**existing["spec"]),
                status=existing["status"],
                validation=existing.get("validation", {}),
                path=(existing.get("validation") or {}).get("path"),
            )

        client_cls, error_cls, require_fn = _CLIENTS.get(request.system, (None, None, None))
        if client_cls is None:
            return self._reject(spec, {"ok": False, "detail": f"Unknown system '{request.system}'."})
        if not hasattr(client_cls, request.client_method):
            return self._reject(
                spec,
                {"ok": False, "detail": f"{client_cls.__name__} has no method '{request.client_method}'."},
            )
        if _route_already_exposed(request):
            return self._reject(
                spec,
                {"ok": False, "detail": f"{request.path} is already exposed by the adapter."},
            )

        source = render_module(request)
        file_path: Optional[Path] = None
        if write_file:
            FORGED_DIR.mkdir(parents=True, exist_ok=True)
            file_path = FORGED_DIR / f"{_module_name(request)}.py"
            file_path.write_text(source, encoding="utf-8")
            try:
                py_compile.compile(str(file_path), doraise=True)
                validation["compiles"] = True
            except py_compile.PyCompileError as exc:
                return self._reject(spec, {"ok": False, "detail": f"generated module failed to compile: {exc}"})
        else:
            validation["compiles"] = True

        live = self._validate_live(request, client_cls, error_cls, require_fn)
        validation.update(live)
        validation["path"] = str(file_path) if file_path else None

        status = "VALIDATED" if live.get("ok") else "REJECTED"
        memory.upsert_forged_tool(spec.model_dump(), status=status, validation=validation)
        return ForgeOutcome(
            spec=spec,
            status=status,
            validation=validation,
            path=str(file_path) if file_path else None,
        )

    def _reject(self, spec: ForgedToolSpec, validation: Dict[str, Any]) -> ForgeOutcome:
        memory.upsert_forged_tool(spec.model_dump(), status="REJECTED", validation=validation)
        return ForgeOutcome(spec=spec, status="REJECTED", validation=validation)

    @staticmethod
    def _validate_live(
        request: ForgeRequest,
        client_cls: Any,
        error_cls: Any,
        require_fn: Any,
    ) -> Dict[str, Any]:
        try:
            client = client_cls(require_fn(), read_only=True)
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            return {"ok": False, "detail": f"client unavailable: {exc}"}
        try:
            method = getattr(client, request.client_method)
            payload = method(**request.sample_arguments)
        except error_cls as exc:
            return {"ok": False, "detail": f"live call failed: {exc}"}
        except TypeError as exc:
            return {"ok": False, "detail": f"sample arguments do not match the method: {exc}"}
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass

        rows = payload if isinstance(payload, list) else [payload]
        sample = rows[0] if rows else None
        return {
            "ok": isinstance(payload, (list, dict)),
            "live": True,
            "sample_size": len(rows),
            "sample_keys": sorted(sample.keys())[:12] if isinstance(sample, dict) else [],
            "sample_arguments": request.sample_arguments,
        }

    # ── approval ────────────────────────────────────────────────────────────
    def approve(self, name: str, actor: str) -> Dict[str, Any]:
        tool = memory.get_forged_tool(name)
        if not tool:
            raise KeyError(f"No forged tool named '{name}'.")
        if tool["status"] != "VALIDATED":
            raise ValueError(f"Tool '{name}' is {tool['status']}; only VALIDATED tools can be approved.")
        memory.upsert_forged_tool(
            tool["spec"],
            status="APPROVED",
            validation={**tool.get("validation", {}), "approved_by": actor},
        )
        return {"name": name, "status": "APPROVED", "approved_by": actor}

    def reject_tool(self, name: str, actor: str, reason: str = "") -> Dict[str, Any]:
        tool = memory.get_forged_tool(name)
        if not tool:
            raise KeyError(f"No forged tool named '{name}'.")
        memory.upsert_forged_tool(
            tool["spec"],
            status="REJECTED",
            validation={**tool.get("validation", {}), "rejected_by": actor, "rejection_reason": reason},
        )
        return {"name": name, "status": "REJECTED"}

    # ── runtime capability ──────────────────────────────────────────────────
    def capability_for(self, tool: Dict[str, Any]) -> Optional[Capability]:
        spec = tool.get("spec") or {}
        system = spec.get("system")
        entry = next(
            (req for req in FORGE_CATALOG.values() if req.name == spec.get("name")),
            None,
        )
        if entry is None or system not in _CLIENTS:
            return None
        client_cls, _error_cls, require_fn = _CLIENTS[system]
        method_name = entry.client_method

        def handler(**kwargs: Any) -> ToolResult:
            client = client_cls(require_fn(), read_only=True)
            try:
                payload = getattr(client, method_name)(**kwargs)
            finally:
                client.close()
            rows = payload if isinstance(payload, list) else [payload]
            record_id = ",".join(str(value) for value in kwargs.values()) or "all"
            return ToolResult(
                data=payload,
                record_type=entry.result_key,
                record_id=record_id,
                provenance="forged_tool",
            )

        return Capability(
            id=f"{system}.{entry.result_key}",
            system=system,
            title=entry.title,
            description=entry.description,
            input_schema=spec.get("input_schema") or {},
            handler=handler,
            read_only=True,
            provenance="forged_tool",
            record_type=entry.result_key,
        )

    def register_approved(self, registry: CapabilityRegistry) -> List[str]:
        registered: List[str] = []
        for tool in memory.list_forged_tools():
            if tool["status"] != "APPROVED":
                continue
            capability = self.capability_for(tool)
            if capability is None:
                continue
            registry.register(capability)
            registered.append(capability.id)
        return registered


def _route_already_exposed(request: ForgeRequest) -> bool:
    adapter = Path(__file__).resolve().parents[2] / "integrations" / request.system / "main.py"
    if not adapter.exists():
        return False
    source = adapter.read_text(encoding="utf-8", errors="replace")
    literal = request.path.split("{")[0].rstrip("/") or request.path
    return f'"{literal}"' in source or f"'{literal}'" in source


def catalogue_descriptors() -> List[Dict[str, Any]]:
    return [
        {
            "capability": key,
            "name": request.name,
            "system": request.system,
            "title": request.title,
            "path": request.path,
            "method": request.client_method,
            "params": [param.model_dump() for param in request.params],
        }
        for key, request in FORGE_CATALOG.items()
    ]
