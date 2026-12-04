"""Read-only capability registry.

Every capability is declared with an explicit input schema, owning system and a
read-only flag. The registry is the *only* way the investigation engine reaches
an external system, so limits, timeouts and provenance are enforced in one
place.

When a Synapse MCP server is registered, its tools are added as capabilities.
Hosted servers (uploaded to the Synapse service and reached through the official
``@2ndbrainlabs-ai/synapse-mcp`` bridge) are labelled
``provenance="synapse_hosted_mcp"``; locally generated servers are labelled
``provenance="mcp_stdio_tool"``. The direct adapter path stays available as an
explicitly labelled fallback (``provenance="direct_adapter"``) so a build
failure never silently breaks the product.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..integrations.dolibarr_client import DolibarrClient, DolibarrError
from ..integrations.gitea_client import GiteaClient, GiteaError


class CapabilityError(RuntimeError):
    pass


class CapabilityTimeout(CapabilityError):
    pass


@dataclass
class Capability:
    id: str
    system: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[..., Any]
    read_only: bool = True
    provenance: str = "direct_adapter"
    record_type: str = "record"

    def descriptor(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "system": self.system,
            "title": self.title,
            "description": self.description,
            "input_schema": self.input_schema,
            "read_only": self.read_only,
            "provenance": self.provenance,
            "record_type": self.record_type,
        }


@dataclass
class ToolResult:
    data: Any
    record_type: str
    record_id: str
    source_updated_at: Optional[str] = None
    provenance: str = "direct_adapter"
    raw: Any = None
    meta: Dict[str, Any] = field(default_factory=dict)


def _schema(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def _string(desc: str) -> Dict[str, Any]:
    return {"type": "string", "description": desc}


def _int(desc: str) -> Dict[str, Any]:
    return {"type": "integer", "description": desc}


def _updated(row: Any) -> Optional[str]:
    if isinstance(row, dict):
        return row.get("updated_at") or row.get("modified")
    return None


def _result(rows: Any, record_type: str, record_id: str) -> ToolResult:
    updated = None
    if isinstance(rows, dict):
        updated = _updated(rows)
    elif isinstance(rows, list) and rows:
        updated = _updated(rows[0])
    return ToolResult(
        data=rows,
        record_type=record_type,
        record_id=record_id,
        source_updated_at=updated,
    )


def known_capability_ids() -> set:
    """Capability ids whose contracts are reviewed in source control.

    Tools that already have a hand-written, code-reviewed capability are safe to
    enable when Synapse discovers the matching MCP tool. Anything else discovered
    later must be reviewed before it becomes invokable.
    """
    return {
        "dolibarr.list_customers",
        "dolibarr.get_customer",
        "dolibarr.list_products",
        "dolibarr.get_product",
        "dolibarr.list_suppliers",
        "dolibarr.list_sales_orders",
        "dolibarr.get_sales_order",
        "dolibarr.list_supplier_orders",
        "gitea.list_issues",
        "gitea.get_issue",
        "gitea.list_comments",
        "gitea.list_labels",
    }


def build_capabilities(
    dolibarr: DolibarrClient, gitea: Optional[GiteaClient]
) -> List[Capability]:
    caps: List[Capability] = [
        Capability(
            id="dolibarr.list_customers",
            system="dolibarr",
            title="Search customers",
            description="Search Dolibarr customer records by name, code, id or email.",
            input_schema=_schema(
                {"search": _string("Name, code, id or email fragment"), "limit": _int("Maximum rows")},
                ["search"],
            ),
            record_type="Customer",
            handler=lambda search, limit=10: _result(
                dolibarr.list_customers(search=search, limit=int(limit)),
                "Customer",
                f"search:{search}",
            ),
        ),
        Capability(
            id="dolibarr.get_customer",
            system="dolibarr",
            title="Read customer",
            description="Read one Dolibarr customer record by numeric id.",
            input_schema=_schema({"customer_id": _int("Dolibarr customer id")}, ["customer_id"]),
            record_type="Customer",
            handler=lambda customer_id: _result(
                dolibarr.get_customer(customer_id), "Customer", str(customer_id)
            ),
        ),
        Capability(
            id="dolibarr.list_suppliers",
            system="dolibarr",
            title="List suppliers",
            description="List Dolibarr supplier records, optionally filtered by name, code or email.",
            input_schema=_schema(
                {"search": _string("Supplier name, code or email fragment"), "limit": _int("Maximum rows")}
            ),
            record_type="Supplier",
            handler=lambda search=None, limit=25: _result(
                dolibarr.list_suppliers(search=search, limit=int(limit)),
                "Supplier",
                f"search:{search or '*'}",
            ),
        ),
        Capability(
            id="dolibarr.list_products",
            system="dolibarr",
            title="List products and stock",
            description="List Dolibarr products including current stock and reorder level.",
            input_schema=_schema({"search": _string("Product ref or label fragment"), "limit": _int("Maximum rows")}),
            record_type="Product",
            handler=lambda search=None, limit=100: _result(
                dolibarr.list_products(search=search, limit=int(limit)),
                "Product",
                f"search:{search or '*'}",
            ),
        ),
        Capability(
            id="dolibarr.get_product",
            system="dolibarr",
            title="Read product",
            description="Read one Dolibarr product including current stock and reorder level.",
            input_schema=_schema({"product_id": _int("Dolibarr product id")}, ["product_id"]),
            record_type="Product",
            handler=lambda product_id: _result(
                dolibarr.get_product(product_id), "Product", str(product_id)
            ),
        ),
        Capability(
            id="dolibarr.list_sales_orders",
            system="dolibarr",
            title="List sales orders",
            description="List Dolibarr sales orders, optionally filtered by customer or status.",
            input_schema=_schema(
                {
                    "customer_id": _int("Dolibarr customer id"),
                    "status": _string("DRAFT, VALIDATED, APPROVED or CLOSED"),
                    "limit": _int("Maximum rows"),
                }
            ),
            record_type="Sales Order",
            handler=lambda customer_id=None, status=None, limit=20: _result(
                dolibarr.list_sales_orders(
                    customer_id=customer_id, status=status, limit=int(limit)
                ),
                "Sales Order",
                f"customer:{customer_id or '*'}:status:{status or '*'}",
            ),
        ),
        Capability(
            id="dolibarr.get_sales_order",
            system="dolibarr",
            title="Read sales order",
            description="Read one Dolibarr sales order including its product lines.",
            input_schema=_schema({"order_id": _int("Dolibarr sales order id")}, ["order_id"]),
            record_type="Sales Order",
            handler=lambda order_id: _result(
                dolibarr.get_sales_order(order_id), "Sales Order", str(order_id)
            ),
        ),
        Capability(
            id="dolibarr.list_supplier_orders",
            system="dolibarr",
            title="List supplier orders",
            description="List Dolibarr supplier orders, optionally filtered by supplier.",
            input_schema=_schema(
                {"supplier_id": _int("Dolibarr supplier id"), "limit": _int("Maximum rows")}
            ),
            record_type="Supplier Order",
            handler=lambda supplier_id=None, limit=25: _result(
                dolibarr.list_supplier_orders(
                    supplier_id=supplier_id, limit=int(limit)
                ),
                "Supplier Order",
                f"supplier:{supplier_id or '*'}",
            ),
        ),
    ]

    if gitea is None:
        return caps

    caps.extend(
        [
            Capability(
                id="gitea.list_issues",
                system="gitea",
                title="List support issues",
                description="List issues in the support repository, optionally filtered by state or label.",
                input_schema=_schema(
                    {
                        "state": _string("open, closed or all"),
                        "label": _string("Comma-separated label names"),
                        "limit": _int("Maximum rows"),
                    }
                ),
                record_type="Issue",
                handler=lambda state="open", label=None, limit=50: _result(
                    gitea.list_issues(state=state, label=label or "", limit=int(limit)),
                    "Issue",
                    f"state:{state}:label:{label or '*'}",
                ),
            ),
            Capability(
                id="gitea.get_issue",
                system="gitea",
                title="Read support issue",
                description="Read one issue by number, including labels and comment count.",
                input_schema=_schema({"number": _int("Gitea issue number")}, ["number"]),
                record_type="Issue",
                handler=lambda number: _result(
                    gitea.get_issue(number), "Issue", str(number)
                ),
            ),
            Capability(
                id="gitea.list_comments",
                system="gitea",
                title="List issue comments",
                description="List the comments on one issue in chronological order.",
                input_schema=_schema({"number": _int("Gitea issue number")}, ["number"]),
                record_type="Comment",
                handler=lambda number: _result(
                    gitea.list_comments(number), "Comment", f"issue:{number}"
                ),
            ),
            Capability(
                id="gitea.list_labels",
                system="gitea",
                title="List support labels",
                description="List the labels configured on the support repository.",
                input_schema=_schema({}),
                record_type="Label",
                handler=lambda: _result(gitea.list_labels(), "Label", "labels"),
            ),
        ]
    )
    return caps


# Adapter endpoints wrap their payload in a named envelope (``{"customers": [...]}``).
# The generated MCP tool returns that envelope verbatim; the direct clients return
# the payload. This map lets an MCP-backed capability hand the investigation
# engine exactly the same shape as the direct adapter, so provenance changes
# without changing downstream behaviour.
_ADAPTER_ENVELOPE: Dict[str, str] = {
    "list_customers": "customers",
    "get_customer": "customer",
    "list_products": "products",
    "get_product": "product",
    "list_suppliers": "suppliers",
    "list_sales_orders": "sales_orders",
    "get_sales_order": "sales_order",
    "list_supplier_orders": "supplier_orders",
    "stock_risk": "products",
    "get_product_purchase_prices": "purchase_prices",
    "get_supplier_products": "products",
    "list_issues": "issues",
    "get_issue": "issue",
    "list_comments": "comments",
    "list_labels": "labels",
}


def _mcp_payload(response: Dict[str, Any]) -> Any:
    content = response.get("content") or []
    if content:
        return content[0]
    return response.get("structured")


def _coerce_arguments(arguments: Dict[str, Any], tool_schema: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Coerce scalar arguments to the types the MCP tool actually declares.

    Synapse 0.1.9 types path parameters as strings even when the FastAPI route
    declares an integer, so ``get_sales_order(order_id=1)`` is rejected with
    ``Expected string, received number``. The registry owns the canonical
    schema; this shim adapts it to the generated tool's schema instead of
    weakening either contract.
    """
    if not tool_schema:
        return arguments
    properties = tool_schema.get("properties") or {}
    coerced: Dict[str, Any] = {}
    for key, value in arguments.items():
        declared = (properties.get(key) or {}).get("type")
        if value is None or isinstance(value, (dict, list)):
            coerced[key] = value
            continue
        try:
            if declared == "string" and not isinstance(value, str):
                coerced[key] = str(value)
            elif declared == "integer" and not isinstance(value, bool):
                coerced[key] = int(value)
            elif declared == "number" and not isinstance(value, bool):
                coerced[key] = float(value)
            elif declared == "boolean":
                coerced[key] = bool(value)
            else:
                coerced[key] = value
        except (TypeError, ValueError):
            coerced[key] = value
    return coerced


def build_mcp_capability(
    base: Capability,
    tool_name: str,
    server: Any,
    hub_getter: Callable[[], Any],
    timeout_seconds: Optional[float] = None,
    tool_schema: Optional[Dict[str, Any]] = None,
) -> Capability:
    """Wrap one Synapse MCP tool as a read-only capability.

    ``server`` is either an ``MCPServerSpec`` (hosted or local) or a local server
    file path. Errors are raised, never swallowed: a failing MCP call must
    surface as an UNAVAILABLE evidence record instead of silently falling back
    to a direct adapter call.
    """
    from ..integrations.mcp_hub import as_spec

    spec = as_spec(server)
    provenance = "synapse_hosted_mcp" if spec.is_hosted else "mcp_stdio_tool"

    def handler(**kwargs: Any) -> ToolResult:
        from ..integrations.mcp_hub import MCPHubError

        hub = hub_getter()
        arguments = _coerce_arguments(kwargs, tool_schema)
        try:
            response = hub.call_tool(
                spec, tool_name, arguments, timeout=timeout_seconds
            )
        except MCPHubError as exc:
            raise CapabilityError(f"{tool_name} MCP call failed: {exc}") from exc
        if response.get("isError"):
            raise CapabilityError(f"{tool_name} returned an error: {response.get('content')}")
        payload = _mcp_payload(response)
        envelope = _ADAPTER_ENVELOPE.get(tool_name)
        data = payload.get(envelope, payload) if isinstance(payload, dict) and envelope else payload
        updated = None
        if isinstance(data, dict):
            updated = data.get("updated_at") or data.get("modified")
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            updated = data[0].get("updated_at") or data[0].get("modified")
        return ToolResult(
            data=data,
            record_type=base.record_type,
            record_id=str(next(iter(kwargs.values()), tool_name)) if kwargs else tool_name,
            source_updated_at=updated,
            provenance=provenance,
            raw=payload,
            meta={
                "mcp_server": spec.label,
                "mcp_transport": spec.transport,
                "mcp_tool": tool_name,
            },
        )

    return Capability(
        id=base.id,
        system=base.system,
        title=base.title,
        description=base.description,
        input_schema=base.input_schema,
        handler=handler,
        read_only=True,
        provenance=provenance,
        record_type=base.record_type,
    )


class CapabilityRegistry:
    def __init__(
        self,
        capabilities: List[Capability],
        *,
        timeout_seconds: float = 25.0,
        max_concurrent: int = 3,
        version: int = 0,
    ):
        self._capabilities: Dict[str, Capability] = {cap.id: cap for cap in capabilities}
        self.timeout_seconds = timeout_seconds
        self.version = version
        self._semaphore = asyncio.Semaphore(max(1, max_concurrent))

    def register(self, capability: Capability) -> None:
        self._capabilities[capability.id] = capability

    def unregister(self, capability_id: str) -> None:
        self._capabilities.pop(capability_id, None)

    def get(self, capability_id: str) -> Optional[Capability]:
        return self._capabilities.get(capability_id)

    def descriptors(self) -> List[Dict[str, Any]]:
        return [cap.descriptor() for cap in sorted(self._capabilities.values(), key=lambda c: c.id)]

    def ids(self) -> List[str]:
        return sorted(self._capabilities)

    @property
    def mcp_backed(self) -> List[str]:
        return sorted(
            cap.id
            for cap in self._capabilities.values()
            if cap.provenance in {"synapse_hosted_mcp", "mcp_stdio_tool"}
        )

    @property
    def direct_backed(self) -> List[str]:
        return sorted(
            cap.id
            for cap in self._capabilities.values()
            if cap.provenance == "direct_adapter"
        )

    def keep_only_mcp(self) -> None:
        """Strict mode: remove every capability not served by Synapse MCP."""
        for capability_id in self.direct_backed:
            self.unregister(capability_id)

    async def invoke(self, capability_id: str, arguments: Optional[Dict[str, Any]] = None) -> ToolResult:
        capability = self._capabilities.get(capability_id)
        if not capability:
            raise CapabilityError(f"Capability '{capability_id}' is not registered or authorised.")
        if not capability.read_only:
            raise CapabilityError(f"Capability '{capability_id}' is not read-only and cannot run inside an investigation.")
        args = arguments or {}
        started = time.perf_counter()
        async with self._semaphore:
            try:
                result = await asyncio.wait_for(asyncio.to_thread(capability.handler, **args), timeout=self.timeout_seconds)
            except asyncio.TimeoutError as exc:
                raise CapabilityTimeout(f"{capability_id} timed out after {self.timeout_seconds}s") from exc
            except (DolibarrError, GiteaError) as exc:
                raise CapabilityError(f"{capability_id} failed: {exc}") from exc
        if not isinstance(result, ToolResult):
            result = ToolResult(data=result, record_type=capability.record_type, record_id=capability_id)
        result.meta.setdefault("duration_ms", round((time.perf_counter() - started) * 1000, 1))
        result.provenance = capability.provenance if result.provenance == "direct_adapter" else result.provenance
        return result


class CapabilityReader:
    """Synchronous vendor-read facade backed by approved capabilities only.

    Entity resolution needs the handful of read methods the Dolibarr and Gitea
    clients expose. In ``strict_synapse`` mode this adapter answers them through
    the capability registry, so a missing or unreviewed Synapse tool is a real
    error instead of a silent direct database read.
    """

    def __init__(self, registry: CapabilityRegistry):
        self.registry = registry

    def _data(self, capability_id: str, **kwargs: Any) -> Any:
        capability = self.registry.get(capability_id)
        if capability is None:
            raise CapabilityError(
                f"Capability '{capability_id}' is not available; strict Synapse mode "
                "does not fall back to the direct vendor adapter."
            )
        result = capability.handler(**kwargs)
        return result.data if isinstance(result, ToolResult) else result

    # ------------------------------------------------------------- Dolibarr
    def list_customers(self, search: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
        try:
            rows = self._data("dolibarr.list_customers", search=search or "", limit=int(limit))
        except (DolibarrError, CapabilityError) as exc:
            raise DolibarrError(str(exc)) from exc
        return rows if isinstance(rows, list) else []

    def get_customer(self, customer_id: Any) -> Dict[str, Any]:
        try:
            row = self._data("dolibarr.get_customer", customer_id=customer_id)
        except (DolibarrError, CapabilityError) as exc:
            raise DolibarrError(str(exc)) from exc
        if not isinstance(row, dict):
            raise DolibarrError(f"Dolibarr customer {customer_id} was not returned by the capability.")
        return row

    def find_customer_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        needle = str(code or "").strip().lower()
        if not needle:
            return None
        for row in self.list_customers(search=code, limit=10):
            if str(row.get("code") or "").strip().lower() == needle or str(
                row.get("code_client") or ""
            ).strip().lower() == needle:
                return row
        return None

    # ---------------------------------------------------------------- Gitea
    def list_issues(
        self, state: str = "open", label: str = "", limit: int = 50
    ) -> List[Dict[str, Any]]:
        try:
            rows = self._data(
                "gitea.list_issues", state=state, label=label or "", limit=int(limit)
            )
        except (GiteaError, CapabilityError) as exc:
            raise GiteaError(str(exc)) from exc
        return rows if isinstance(rows, list) else []
