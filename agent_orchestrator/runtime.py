"""Process-wide runtime container.

Clients are constructed lazily so the API can boot (and report a truthful
BLOCKED state) even when Dolibarr, Gitea, Synapse or the model provider are not
configured.
"""
from __future__ import annotations

import re
import threading
from typing import Any, Dict, Optional

from .config import (
    ConfigError,
    Settings,
    get_settings,
    require_dolibarr_read,
    require_dolibarr_write,
    require_gitea_read,
    require_gitea_write,
)
from . import auth
from .governance.approval import ApprovalService, ExecutionEngine
from .integrations.dolibarr_client import DolibarrClient, DolibarrError
from .integrations.gitea_client import GiteaClient, GiteaError
from .intelligence.llm import LLMClient
from .intelligence.semantic import SemanticIndex
from .orchestration.capabilities import CapabilityRegistry, build_capabilities
from .orchestration.investigation_engine import InvestigationEngine
from .persistence import repository


class Runtime:
    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._dolibarr: Optional[DolibarrClient] = None
        self._gitea: Optional[GiteaClient] = None
        self._llm: Optional[LLMClient] = None
        self._semantic: Optional[SemanticIndex] = None
        self._registry: Optional[CapabilityRegistry] = None
        self._council: Any = None
        self._lock = threading.Lock()
        # Sign approvals with the same centrally managed secret the API uses.
        self._approval_secret = auth.approval_secret()

    # ------------------------------------------------------------------ clients
    def dolibarr_read(self) -> DolibarrClient:
        if self._dolibarr is None:
            with self._lock:
                if self._dolibarr is None:
                    self._dolibarr = DolibarrClient(require_dolibarr_read(), read_only=True)
        return self._dolibarr

    def gitea_read(self) -> Optional[GiteaClient]:
        if not self.settings.gitea.read_configured:
            return None
        if self._gitea is None:
            with self._lock:
                if self._gitea is None:
                    self._gitea = GiteaClient(require_gitea_read(), read_only=True)
        return self._gitea

    def dolibarr_write_factory(self):
        config = require_dolibarr_write()
        return DolibarrClient(
            config,
            api_key=config.write_api_key,
            read_only=False,
        )

    def gitea_write_factory(self):
        config = require_gitea_write()
        return GiteaClient(config, token=config.write_token, read_only=False)

    def llm(self) -> LLMClient:
        if self._llm is None:
            self._llm = LLMClient(
                self.settings.llm,
                fallback=self.settings.llm_fallback,
                max_retries=self.settings.limits.max_model_retries,
            )
        return self._llm

    def semantic(self) -> Optional[SemanticIndex]:
        if self._semantic is None and self.settings.sie.enabled:
            self._semantic = SemanticIndex(self.settings.sie)
        return self._semantic

    # -------------------------------------------------------------- orchestration
    def registry(self) -> CapabilityRegistry:
        if self._registry is None:
            version = self._ensure_registry_version()
            direct = build_capabilities(self.dolibarr_read(), self.gitea_read())
            registry = CapabilityRegistry(
                direct,
                timeout_seconds=min(25.0, self.settings.limits.max_seconds),
                max_concurrent=self.settings.limits.max_concurrent_calls,
                version=version,
            )
            if version > 0:
                self._register_adopted_capabilities(registry, version)
            else:
                # No adoption record yet: fall back to the latest verified build
                # so MCP still takes precedence over the direct adapter.
                self._overlay_latest_build(registry)
            if self.settings.investigation_mode == "strict_synapse":
                # Strict mode is truthful: only Synapse-generated capabilities
                # remain. Missing tools block the investigation instead of
                # silently reaching the vendor API directly.
                registry.keep_only_mcp()
            self._registry = registry
        return self._registry

    def invalidate_registry(self) -> None:
        """Drop the cached registry after a build/refresh/review changed it."""
        self._registry = None

    def _ensure_registry_version(self) -> int:
        version = repository.get_active_registry_version()
        if version > 0:
            return version
        for integration_id in ("dolibarr", "gitea"):
            latest = repository.get_latest_build(integration_id)
            if not latest or latest.get("status") != "SUCCEEDED":
                continue
            tools = repository.list_generated_tools(latest["build_id"])
            if not tools:
                continue
            from .orchestration.capabilities import known_capability_ids

            provenance = "synapse_hosted_mcp" if latest.get("transport") == "hosted" else "mcp_stdio_tool"
            repository.adopt_capabilities(
                integration_id=integration_id,
                build_id=latest["build_id"],
                tools=tools,
                provenance=provenance,
                known_capability_ids=known_capability_ids(),
            )
        return repository.get_active_registry_version()

    def _register_adopted_capabilities(self, registry: CapabilityRegistry, version: int) -> None:
        """Register every enabled capability from the active registry version."""
        from .integrations.mcp_hub import get_hub
        from .orchestration.capabilities import Capability, build_mcp_capability

        for row in repository.list_capability_registry(version):
            if not row["enabled"]:
                continue
            if row["provenance"] not in {"synapse_hosted_mcp", "mcp_stdio_tool"}:
                continue
            spec = self.mcp_server_spec(row["integration_id"])
            if spec is None:
                continue
            capability_id = row["capability_id"]
            base = registry.get(capability_id)
            if base is None:
                base = Capability(
                    id=capability_id,
                    system=row["integration_id"],
                    title=row["tool_name"],
                    description=row["description"] or f"Synapse-discovered tool {row['tool_name']}",
                    input_schema=row["input_schema"] or {},
                    handler=lambda **_: None,
                    record_type="Record",
                )
            registry.register(
                build_mcp_capability(
                    base,
                    row["tool_name"],
                    spec,
                    get_hub,
                    tool_schema=row["input_schema"] or {},
                )
            )

    def _overlay_latest_build(self, registry: CapabilityRegistry) -> None:
        """Legacy fallback: overlay tools from the latest verified build."""
        from .integrations.mcp_hub import get_hub
        from .orchestration.capabilities import build_mcp_capability

        for integration_id in ("dolibarr", "gitea"):
            latest = repository.get_latest_build(integration_id)
            if not latest or latest.get("status") != "SUCCEEDED":
                continue
            spec = self.mcp_server_spec(integration_id)
            if spec is None:
                continue
            tools = repository.list_generated_tools(latest["build_id"])
            tool_schemas = {tool["name"]: tool.get("inputSchema") or {} for tool in tools}
            if not tool_schemas:
                continue
            for capability_id in registry.ids():
                if not capability_id.startswith(f"{integration_id}."):
                    continue
                tool_name = capability_id.split(".", 1)[1]
                if tool_name not in tool_schemas:
                    continue
                base = registry.get(capability_id)
                if base is None:
                    continue
                registry.register(
                    build_mcp_capability(
                        base,
                        tool_name,
                        spec,
                        get_hub,
                        tool_schema=tool_schemas.get(tool_name),
                    )
                )

    def mcp_server_spec(self, integration_id: str):
        """Resolve the Synapse MCP server that should serve this integration.

        Preference order is explicit and honest:

        1. a successful *hosted* build with a recorded server id (real Synapse
           cloud server, launched through the official bridge);
        2. a local generated ``*_server.py`` that still exists.

        ``SYNAPSE_MCP_TRANSPORT`` can pin one transport. Returns ``None`` when no
        usable server exists; callers must then use the direct adapter.
        """
        from pathlib import Path

        from .integrations.mcp_hub import MCPServerSpec

        latest = repository.get_latest_build(integration_id)
        if not latest or latest.get("status") != "SUCCEEDED":
            return None
        meta = latest.get("metadata") or {}
        transport = meta.get("transport") or ("local" if latest.get("generated_path") else "hosted")
        mode = self.settings.synapse_mcp.transport
        adapter_url = (
            self.settings.dolibarr_adapter_url
            if integration_id == "dolibarr"
            else self.settings.gitea_adapter_url
        )

        if mode in {"auto", "hosted"} and transport == "hosted":
            server_id = meta.get("server_id") or self.settings.synapse_mcp.server_id_for(integration_id)
            if server_id and self.settings.synapse_mcp.api_key:
                return MCPServerSpec.hosted(
                    server_id=server_id,
                    package=self.settings.synapse_mcp.package,
                    api_key=self.settings.synapse_mcp.api_key,
                    endpoint_base_url=adapter_url,
                )

        if mode in {"auto", "local"}:
            path = latest.get("generated_path")
            if path and Path(path).exists():
                return MCPServerSpec.local(path, {"ENDPOINT_BASE_URL": adapter_url})
        return None

    def investigation_engine(self) -> InvestigationEngine:
        return InvestigationEngine(
            self.dolibarr_read(),
            self.gitea_read(),
            llm=self.llm(),
            registry=self.registry(),
            limits=self.settings.limits,
            semantic=self.semantic(),
            read_mode=self.settings.investigation_mode,
        )

    def council(self):
        """Opt-in LangGraph council pipeline (additive; default path untouched)."""
        if self._council is None:
            from .council.graph import CouncilGraph
            from .council.toolforge import ForgeService

            registry = self.registry()
            if self.settings.council.enabled and self.settings.council.allow_tool_forge:
                ForgeService(registry).register_approved(registry)
            self._council = CouncilGraph(
                engine=self.investigation_engine(),
                registry=registry,
                llm=self.llm(),
                semantic=self.semantic(),
                settings=self.settings,
            )
        return self._council

    def execution_engine(self) -> ExecutionEngine:
        return ExecutionEngine(
            self.dolibarr_read(),
            self.gitea_read(),
            dolibarr_write_factory=self.dolibarr_write_factory if self.settings.dolibarr.write_configured else None,
            gitea_write_factory=self.gitea_write_factory if self.settings.gitea.write_configured else None,
        )

    def approvals(self) -> ApprovalService:
        return ApprovalService(
            self.dolibarr_read(),
            self.gitea_read(),
            self.execution_engine(),
            secret=self._approval_secret,
        )

    # ------------------------------------------------------------------ health
    def health(self) -> Dict[str, Any]:
        dolibarr = self._probe_dolibarr()
        gitea = self._probe_gitea()
        synapse = self._probe_synapse()
        return {
            "mode": self.settings.mode,
            "dolibarr": dolibarr,
            "gitea": gitea,
            "synapse": synapse,
            "llm": {
                "status": "CONFIGURED" if self.llm().enabled else "NOT_CONFIGURED",
                "provider": self.settings.llm.provider,
                "model": self.settings.llm.model,
                "fallback_provider": self.settings.llm_fallback.provider,
                "fallback_model": self.settings.llm_fallback.model,
                "fallback_enabled": self.settings.llm_fallback.enabled,
            },
            "semantic": {
                "status": "CONFIGURED" if self.settings.sie.enabled else "NOT_CONFIGURED",
                "provider": "sie" if self.settings.sie.enabled else "none",
                "model": self.settings.sie.encode_model if self.settings.sie.enabled else "",
            },
            "council": {
                "status": "ENABLED" if self.settings.council.enabled else "DISABLED",
                "default_variant": self.settings.council.default_variant,
                "tool_forge": self.settings.council.allow_tool_forge,
            },
            "missing_live_requirements": self.settings.missing_live_requirements(),
            "missing_write_requirements": self.settings.missing_write_requirements(),
            "config": self.settings.snapshot(),
        }

    def _probe_dolibarr(self) -> Dict[str, Any]:
        if not self.settings.dolibarr.read_configured:
            return {"status": "NOT_CONFIGURED", "detail": "Set DOLIBARR_BASE_URL and DOLIBARR_API_KEY."}
        import time

        started = time.perf_counter()
        try:
            client = self.dolibarr_read()
            who = client.whoami()
            latency = round((time.perf_counter() - started) * 1000, 1)
            detail = {"user": who.get("user"), "base_url": self.settings.dolibarr.base_url}
            repository.upsert_integration_health("dolibarr", "CONNECTED", latency, detail)
            return {"status": "CONNECTED", "latency_ms": latency, **detail}
        except (ConfigError, DolibarrError) as exc:
            latency = round((time.perf_counter() - started) * 1000, 1)
            repository.upsert_integration_health("dolibarr", "UNAVAILABLE", latency, {"error": str(exc)})
            return {"status": "UNAVAILABLE", "latency_ms": latency, "detail": str(exc)}

    def _probe_gitea(self) -> Dict[str, Any]:
        if not self.settings.gitea.read_configured:
            return {
                "status": "NOT_CONFIGURED",
                "detail": "Set GITEA_BASE_URL, GITEA_TOKEN, GITEA_OWNER and GITEA_REPO.",
            }
        import time

        started = time.perf_counter()
        try:
            client = self.gitea_read()
            assert client is not None
            who = client.whoami()
            repo = client.repository()
            latency = round((time.perf_counter() - started) * 1000, 1)
            detail = {
                "user": who.get("user"),
                "base_url": self.settings.gitea.base_url,
                "repository": repo.get("full_name"),
                "open_issues": repo.get("open_issues"),
            }
            repository.upsert_integration_health("gitea", "CONNECTED", latency, detail)
            return {"status": "CONNECTED", "latency_ms": latency, **detail}
        except (ConfigError, GiteaError) as exc:
            latency = round((time.perf_counter() - started) * 1000, 1)
            repository.upsert_integration_health("gitea", "UNAVAILABLE", latency, {"error": str(exc)})
            return {"status": "UNAVAILABLE", "latency_ms": latency, "detail": str(exc)}

    def _probe_synapse(self) -> Dict[str, Any]:
        from .integrations.synapse_cli import SynapseCLI

        cli = SynapseCLI(self.settings.synapse)
        if not cli.available:
            return {"status": "NOT_INSTALLED", "executable": self.settings.synapse.executable}
        diagnostics = cli.diagnostics()
        latest_dolibarr = repository.get_latest_build("dolibarr")
        latest_gitea = repository.get_latest_build("gitea")
        mcp_servers: Dict[str, Any] = {}
        for integration_id in ("dolibarr", "gitea"):
            spec = self.mcp_server_spec(integration_id)
            mcp_servers[integration_id] = {
                "transport": spec.transport if spec else None,
                "server_id": spec.server_id if spec else None,
                "server": spec.label if spec else None,
            }
        return {
            "status": "AVAILABLE" if diagnostics.get("available") else "ERROR",
            "investigation_mode": self.settings.investigation_mode,
            "registry_version": repository.get_active_registry_version(),
            **diagnostics,
            "quota": _cached_synapse_quota(cli),
            "mcp": {
                "transport_mode": self.settings.synapse_mcp.transport,
                "hosted_ready": self.settings.synapse_mcp.hosted_ready,
                "servers": mcp_servers,
            },
            "latest_builds": {"dolibarr": latest_dolibarr, "gitea": latest_gitea},
        }


_MCP_QUOTA_RE = re.compile(r"MCP servers\s+(\d+)\s*/\s*(\d+)\s*used", re.IGNORECASE)
_LINES_QUOTA_RE = re.compile(r"Lines indexed\s+([\d.]+[KMB]?)\s*/\s*([\d.]+[KMB]?)", re.IGNORECASE)


def _parse_synapse_quota(text: str) -> Dict[str, Any]:
    """Read the real account quota the CLI reports. Never estimate it."""
    quota: Dict[str, Any] = {}
    mcp = _MCP_QUOTA_RE.search(text or "")
    if mcp:
        quota["mcp_servers_used"] = int(mcp.group(1))
        quota["mcp_servers_limit"] = int(mcp.group(2))
    lines = _LINES_QUOTA_RE.search(text or "")
    if lines:
        quota["lines_indexed"] = lines.group(1)
        quota["lines_limit"] = lines.group(2)
    return quota


_quota_cache: Dict[str, Any] = {"at": 0.0, "quota": {}}
_quota_lock = threading.Lock()


def _cached_synapse_quota(cli: Any, ttl: float = 30.0) -> Dict[str, Any]:
    """`synapse info` is a subprocess; do not run it on every status poll."""
    import time

    now = time.time()
    with _quota_lock:
        if now - float(_quota_cache["at"]) < ttl:
            return dict(_quota_cache["quota"])
    info = cli.info_text()
    quota = _parse_synapse_quota(info.stdout)
    with _quota_lock:
        _quota_cache["at"] = time.time()
        _quota_cache["quota"] = quota
    return quota


_runtime: Optional[Runtime] = None
_runtime_lock = threading.Lock()


def get_runtime() -> Runtime:
    global _runtime
    if _runtime is None:
        with _runtime_lock:
            if _runtime is None:
                _runtime = Runtime()
    return _runtime


def set_runtime(runtime: Optional[Runtime]) -> None:
    """Test seam: replace the process runtime."""
    global _runtime
    _runtime = runtime


def reset_runtime() -> None:
    global _runtime
    _runtime = None
