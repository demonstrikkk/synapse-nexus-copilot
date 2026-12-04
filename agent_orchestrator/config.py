"""Central configuration for Synapse Nexus.

All secrets come from the environment. Nothing here is a production credential.
The module is import-safe: missing external configuration does not crash the
process, but ``missing_live_requirements()`` reports exactly what is missing so
the API and UI can show a truthful BLOCKED state instead of inventing data.

Two independent vendor applications form the operational estate:

* **Dolibarr** (ERP/CRM) — customers, products, stock, sales orders and
  supplier orders, reached over its REST API.
* **Gitea** (issue desk) — the support queue, reached over its REST API.

Each has a *read* credential used by discovery/investigation and a separate
*write* credential used only by the governed execution engine.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Dict, List, Optional
from urllib.parse import urlparse


class ConfigError(RuntimeError):
    """Raised when a requested capability is missing required configuration."""


def _load_env_files() -> None:
    """Load ``.env.local`` then ``.env`` without overriding real env vars.

    Dependency-free so the app boots from a clean checkout. Values already set
    in the process environment always win, which keeps CI and container
    deployments authoritative.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in (".env.local", ".env"):
        path = root / name
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] in {'"', "'"} and value[-1] == value[0]:
                value = value[1:-1]
            if key and key not in os.environ:
                os.environ[key] = value


_load_env_files()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _valid_url(value: str) -> bool:
    if not value:
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


@dataclass(frozen=True)
class DolibarrConfig:
    base_url: str = ""
    api_key: str = ""
    write_api_key: str = ""
    timeout_seconds: float = 20.0
    page_size: int = 50
    verify_tls: bool = True

    @property
    def read_configured(self) -> bool:
        return _valid_url(self.base_url) and bool(self.api_key)

    @property
    def write_configured(self) -> bool:
        return self.read_configured and bool(self.write_api_key)

    @property
    def has_separate_write_credentials(self) -> bool:
        return bool(self.write_api_key) and self.write_api_key != self.api_key


@dataclass(frozen=True)
class GiteaConfig:
    base_url: str = ""
    token: str = ""
    write_token: str = ""
    owner: str = ""
    repo: str = ""
    timeout_seconds: float = 20.0
    page_size: int = 50
    verify_tls: bool = True

    @property
    def read_configured(self) -> bool:
        return (
            _valid_url(self.base_url)
            and bool(self.token)
            and bool(self.owner)
            and bool(self.repo)
        )

    @property
    def write_configured(self) -> bool:
        return self.read_configured and bool(self.write_token)

    @property
    def has_separate_write_credentials(self) -> bool:
        return bool(self.write_token) and self.write_token != self.token

    @property
    def repository(self) -> str:
        return f"{self.owner}/{self.repo}"


@dataclass(frozen=True)
class SynapseCLIConfig:
    executable: str = ""
    provider: str = "anthropic"
    model: str = ""
    llm_base_url: str = ""
    llm_api_key: str = ""
    build_timeout_seconds: int = 900
    dolibarr_project_dir: str = ""
    gitea_project_dir: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.executable)


@dataclass(frozen=True)
class SynapseMCPConfig:
    """How the Synapse-generated MCP servers are reached at runtime.

    ``hosted`` is the production path: the server definition lives in the
    Synapse service (uploaded by ``synapse build``), and the official
    ``@2ndbrainlabs-ai/synapse-mcp`` bridge resolves it with the API key. This is
    what makes the API key do real work instead of only producing local files.

    ``local`` runs the generated ``*_server.py`` directly and needs no Synapse
    account. ``auto`` prefers a recorded hosted build and falls back to a local
    artifact.
    """

    transport: str = "auto"  # auto | hosted | local
    package: str = "@2ndbrainlabs-ai/synapse-mcp"
    api_key: str = ""
    dolibarr_server_id: str = ""
    gitea_server_id: str = ""
    connect_timeout_seconds: float = 180.0

    def server_id_for(self, integration_id: str) -> str:
        if integration_id == "dolibarr":
            return self.dolibarr_server_id
        if integration_id == "gitea":
            return self.gitea_server_id
        return ""

    @property
    def hosted_ready(self) -> bool:
        return bool(self.api_key)


@dataclass(frozen=True)
class LLMConfig:
    provider: str = "none"  # anthropic | openai | none
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    timeout_seconds: float = 45.0
    max_output_tokens: int = 2048

    @property
    def enabled(self) -> bool:
        return self.provider in {"anthropic", "openai"} and bool(self.api_key) and bool(self.model)


@dataclass(frozen=True)
class SIEConfig:
    """Superlinked Inference Engine — embeddings for semantic intent assist.

    Optional. When the key is absent the product runs on deterministic rules and
    the primary LLM only; nothing else changes.
    """

    api_key: str = ""
    base_url: str = "https://api.superlinked.com"
    encode_model: str = "BAAI/bge-m3"
    timeout_seconds: float = 120.0

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.base_url and self.encode_model)


@dataclass(frozen=True)
class CouncilConfig:
    """Opt-in LangGraph council pipeline.

    Default-off on purpose: the verified single-engine investigation path stays
    the product default until the council is measured against it. Enabling this
    flag only exposes ``/api/council/*``; it does not change any existing route.
    """

    enabled: bool = False
    default_variant: str = "v3_supervisor"
    max_debate_rounds: int = 2
    max_tool_calls: int = 18
    allow_tool_forge: bool = True
    memory_limit: int = 5

    @property
    def available(self) -> bool:
        return self.enabled


@dataclass(frozen=True)
class Limits:
    max_tool_calls: int = 12
    max_seconds: float = 90.0
    max_steps: int = 10
    max_concurrent_calls: int = 3
    max_response_bytes: int = 2_000_000
    max_model_retries: int = 1


@dataclass(frozen=True)
class Settings:
    mode: str = "live"  # live | degraded
    environment: str = "development"  # development | staging | production
    dolibarr: DolibarrConfig = field(default_factory=DolibarrConfig)
    gitea: GiteaConfig = field(default_factory=GiteaConfig)
    synapse: SynapseCLIConfig = field(default_factory=SynapseCLIConfig)
    synapse_mcp: SynapseMCPConfig = field(default_factory=SynapseMCPConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    llm_fallback: LLMConfig = field(default_factory=LLMConfig)
    sie: SIEConfig = field(default_factory=SIEConfig)
    council: CouncilConfig = field(default_factory=CouncilConfig)
    limits: Limits = field(default_factory=Limits)
    jwt_secret: str = ""
    approval_secret: str = ""
    allow_degraded_startup: bool = True
    # Seeding the three demo operators is an explicit demonstration choice, not
    # the default behaviour of a live deployment.
    demo_seed: bool = False
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "Bootstrap Administrator"
    # auto               = prefer Synapse MCP, direct adapter remains labelled
    # strict_synapse     = investigation reads must use approved Synapse tools
    # diagnostic_direct  = direct adapters only, clearly labelled
    investigation_mode: str = "auto"
    # The FastAPI app still mounts the retired sandbox routes for source
    # compatibility. They are disabled by default and must be switched on
    # explicitly; they are not part of the live product.
    legacy_sandbox: bool = False
    stream_token_ttl_seconds: int = 60
    webhook_secret: str = ""
    # Requests per minute per credential/IP. 0 disables the in-process limiter.
    rate_limit_per_minute: int = 300
    dolibarr_adapter_url: str = "http://127.0.0.1:8121"
    gitea_adapter_url: str = "http://127.0.0.1:8122"

    def startup_errors(self) -> List[str]:
        """Fatal misconfiguration that must stop a live process.

        A live enterprise deployment must never silently invent an ephemeral
        signing secret or create known demo accounts.
        """
        errors: List[str] = []
        if self.mode == "live":
            if not self.jwt_secret:
                errors.append(
                    "SYNAPSE_JWT_SECRET is required in live mode; refusing to sign tokens "
                    "with an ephemeral secret."
                )
            if not self.approval_secret:
                errors.append(
                    "SYNAPSE_APPROVAL_SECRET is required in live mode; refusing to sign "
                    "approvals with an ephemeral secret."
                )
        if self.demo_seed and self.environment not in {"development", "test"}:
            errors.append(
                f"NEXUS_DEMO_SEED=true is not allowed in NEXUS_ENV={self.environment}; "
                "demo accounts must never be active outside development."
            )
        if self.investigation_mode not in {"auto", "strict_synapse", "diagnostic_direct"}:
            errors.append(
                "NEXUS_INVESTIGATION_MODE must be auto, strict_synapse or diagnostic_direct."
            )
        return errors

    def missing_live_requirements(self) -> List[str]:
        missing: List[str] = []
        if not self.dolibarr.read_configured:
            missing.append("Dolibarr: set DOLIBARR_BASE_URL and DOLIBARR_API_KEY")
        if not self.gitea.read_configured:
            missing.append(
                "Gitea: set GITEA_BASE_URL, GITEA_TOKEN, GITEA_OWNER and GITEA_REPO"
            )
        if not self.synapse.configured:
            missing.append("Synapse CLI: `synapse` not found on PATH (or set SYNAPSE_CLI_PATH)")
        return missing

    def missing_write_requirements(self) -> List[str]:
        missing: List[str] = []
        if not self.dolibarr.write_configured:
            missing.append(
                "Dolibarr write: set DOLIBARR_WRITE_API_KEY "
                "(must belong to a dedicated execution user, not the read user)"
            )
        if not self.gitea.write_configured:
            missing.append("Gitea write: set GITEA_WRITE_TOKEN")
        return missing

    def snapshot(self) -> Dict[str, object]:
        """Safe, secret-free configuration snapshot for the API/UI."""
        return {
            "mode": self.mode,
            "environment": self.environment,
            "demo_seed": self.demo_seed,
            "investigation_mode": self.investigation_mode,
            "legacy_sandbox": self.legacy_sandbox,
            "dolibarr": {
                "base_url": self.dolibarr.base_url,
                "read_configured": self.dolibarr.read_configured,
                "write_configured": self.dolibarr.write_configured,
                "separate_write_credentials": self.dolibarr.has_separate_write_credentials,
            },
            "gitea": {
                "base_url": self.gitea.base_url,
                "repository": self.gitea.repository,
                "read_configured": self.gitea.read_configured,
                "write_configured": self.gitea.write_configured,
                "separate_write_credentials": self.gitea.has_separate_write_credentials,
            },
            "synapse": {
                "executable": self.synapse.executable,
                "provider": self.synapse.provider,
                "model": self.synapse.model,
                "configured": self.synapse.configured,
            },
            "synapse_mcp": {
                "transport": self.synapse_mcp.transport,
                "package": self.synapse_mcp.package,
                "hosted_ready": self.synapse_mcp.hosted_ready,
                "server_ids": {
                    "dolibarr": self.synapse_mcp.dolibarr_server_id,
                    "gitea": self.synapse_mcp.gitea_server_id,
                },
            },
            "llm": {
                "provider": self.llm.provider,
                "model": self.llm.model,
                "enabled": self.llm.enabled,
                "fallback_provider": self.llm_fallback.provider,
                "fallback_model": self.llm_fallback.model,
                "fallback_enabled": self.llm_fallback.enabled,
            },
            "sie": {
                "enabled": self.sie.enabled,
                "base_url": self.sie.base_url,
                "encode_model": self.sie.encode_model,
            },
            "council": {
                "enabled": self.council.enabled,
                "default_variant": self.council.default_variant,
                "max_debate_rounds": self.council.max_debate_rounds,
                "max_tool_calls": self.council.max_tool_calls,
                "allow_tool_forge": self.council.allow_tool_forge,
            },
            "limits": {
                "max_tool_calls": self.limits.max_tool_calls,
                "max_seconds": self.limits.max_seconds,
                "max_steps": self.limits.max_steps,
            },
            "adapters": {
                "dolibarr": self.dolibarr_adapter_url,
                "gitea": self.gitea_adapter_url,
            },
            "missing_live_requirements": self.missing_live_requirements(),
            "missing_write_requirements": self.missing_write_requirements(),
        }


def _detect_synapse_executable() -> str:
    configured = _env("SYNAPSE_CLI_PATH")
    if configured:
        return configured
    import shutil

    for candidate in ("synapse", "synapse.cmd", "synapse.exe", "synapse.ps1"):
        found = shutil.which(candidate)
        if found:
            return found
    return ""


def _default_synapse_project_dir(name: str) -> str:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    return str(root / "integrations" / name)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    mode = _env("NEXUS_MODE", "live").lower() or "live"
    # A live (demo/enterprise) deployment reads through approved Synapse
    # capabilities by default. Development and test runs may still use the
    # direct adapter unless strict mode is requested explicitly.
    default_mode = "strict_synapse" if mode == "live" else "auto"
    return Settings(
        mode=mode,
        environment=_env("NEXUS_ENV", "development").lower() or "development",
        demo_seed=_env_bool("NEXUS_DEMO_SEED", False),
        bootstrap_admin_username=_env("NEXUS_BOOTSTRAP_ADMIN_USERNAME"),
        bootstrap_admin_password=_env("NEXUS_BOOTSTRAP_ADMIN_PASSWORD"),
        bootstrap_admin_name=_env("NEXUS_BOOTSTRAP_ADMIN_NAME", "Bootstrap Administrator")
        or "Bootstrap Administrator",
        investigation_mode=(_env("NEXUS_INVESTIGATION_MODE", default_mode).lower() or default_mode),
        legacy_sandbox=_env_bool("NEXUS_LEGACY_SANDBOX", False),
        webhook_secret=_env("NEXUS_WEBHOOK_SECRET"),
        rate_limit_per_minute=_env_int("NEXUS_RATE_LIMIT_PER_MINUTE", 300),
        dolibarr=DolibarrConfig(
            base_url=_env("DOLIBARR_BASE_URL").rstrip("/"),
            api_key=_env("DOLIBARR_API_KEY"),
            write_api_key=_env("DOLIBARR_WRITE_API_KEY"),
            timeout_seconds=_env_float("DOLIBARR_TIMEOUT_SECONDS", 20.0),
            page_size=_env_int("DOLIBARR_PAGE_SIZE", 50),
            verify_tls=not _env_bool("DOLIBARR_INSECURE_TLS", False),
        ),
        gitea=GiteaConfig(
            base_url=_env("GITEA_BASE_URL").rstrip("/"),
            token=_env("GITEA_TOKEN"),
            write_token=_env("GITEA_WRITE_TOKEN"),
            owner=_env("GITEA_OWNER"),
            repo=_env("GITEA_REPO"),
            timeout_seconds=_env_float("GITEA_TIMEOUT_SECONDS", 20.0),
            page_size=_env_int("GITEA_PAGE_SIZE", 50),
            verify_tls=not _env_bool("GITEA_INSECURE_TLS", False),
        ),
        synapse=SynapseCLIConfig(
            executable=_detect_synapse_executable(),
            provider=_env("SYNAPSE_PROVIDER", "anthropic"),
            model=_env("SYNAPSE_MODEL"),
            llm_base_url=_env("SYNAPSE_LLM_BASE_URL"),
            llm_api_key=_env("SYNAPSE_LLM_API_KEY"),
            build_timeout_seconds=_env_int("SYNAPSE_BUILD_TIMEOUT_SECONDS", 900),
            dolibarr_project_dir=_env("SYNAPSE_DOLIBARR_PROJECT_DIR")
            or _default_synapse_project_dir("dolibarr"),
            gitea_project_dir=_env("SYNAPSE_GITEA_PROJECT_DIR")
            or _default_synapse_project_dir("gitea"),
        ),
        synapse_mcp=SynapseMCPConfig(
            transport=(_env("SYNAPSE_MCP_TRANSPORT", "auto").lower() or "auto"),
            package=_env("SYNAPSE_MCP_PACKAGE", "@2ndbrainlabs-ai/synapse-mcp")
            or "@2ndbrainlabs-ai/synapse-mcp",
            api_key=_env("SYNAPSE_API_KEY"),
            dolibarr_server_id=_env("SYNAPSE_DOLIBARR_SERVER_ID"),
            gitea_server_id=_env("SYNAPSE_GITEA_SERVER_ID"),
            connect_timeout_seconds=_env_float("SYNAPSE_MCP_CONNECT_TIMEOUT_SECONDS", 180.0),
        ),
        llm=LLMConfig(
            provider=_env("LLM_PROVIDER", "none").lower() or "none",
            base_url=_env("LLM_BASE_URL").rstrip("/"),
            api_key=_env("LLM_API_KEY") or _env("ANTHROPIC_API_KEY"),
            model=_env("LLM_MODEL"),
            timeout_seconds=_env_float("LLM_TIMEOUT_SECONDS", 45.0),
            max_output_tokens=_env_int("LLM_MAX_OUTPUT_TOKENS", 2048),
        ),
        llm_fallback=LLMConfig(
            provider=_env("LLM_FALLBACK_PROVIDER", "none").lower() or "none",
            base_url=_env("LLM_FALLBACK_BASE_URL").rstrip("/"),
            api_key=_env("LLM_FALLBACK_API_KEY"),
            model=_env("LLM_FALLBACK_MODEL"),
            timeout_seconds=_env_float("LLM_FALLBACK_TIMEOUT_SECONDS", 60.0),
            max_output_tokens=_env_int("LLM_MAX_OUTPUT_TOKENS", 2048),
        ),
        sie=SIEConfig(
            api_key=_env("SIE_API_KEY"),
            base_url=(_env("SIE_BASE_URL", "https://api.superlinked.com").rstrip("/") or "https://api.superlinked.com"),
            encode_model=_env("SIE_ENCODE_MODEL", "BAAI/bge-m3") or "BAAI/bge-m3",
            timeout_seconds=_env_float("SIE_TIMEOUT_SECONDS", 120.0),
        ),
        council=CouncilConfig(
            enabled=_env_bool("NEXUS_COUNCIL_ENABLED", False),
            default_variant=_env("NEXUS_COUNCIL_DEFAULT_VARIANT", "v3_supervisor") or "v3_supervisor",
            max_debate_rounds=_env_int("NEXUS_COUNCIL_MAX_ROUNDS", 2),
            max_tool_calls=_env_int("NEXUS_COUNCIL_MAX_TOOL_CALLS", 18),
            allow_tool_forge=_env_bool("NEXUS_COUNCIL_ALLOW_TOOL_FORGE", True),
            memory_limit=_env_int("NEXUS_COUNCIL_MEMORY_LIMIT", 5),
        ),
        limits=Limits(
            max_tool_calls=_env_int("NEXUS_MAX_TOOL_CALLS", 12),
            max_seconds=_env_float("NEXUS_MAX_INVESTIGATION_SECONDS", 90.0),
            max_steps=_env_int("NEXUS_MAX_STEPS", 10),
            max_concurrent_calls=_env_int("NEXUS_MAX_CONCURRENT_CALLS", 3),
            max_response_bytes=_env_int("NEXUS_MAX_RESPONSE_BYTES", 2_000_000),
            max_model_retries=_env_int("NEXUS_MAX_MODEL_RETRIES", 1),
        ),
        jwt_secret=_env("SYNAPSE_JWT_SECRET"),
        approval_secret=_env("SYNAPSE_APPROVAL_SECRET"),
        allow_degraded_startup=_env_bool("NEXUS_ALLOW_DEGRADED", True),
        stream_token_ttl_seconds=_env_int("NEXUS_STREAM_TOKEN_TTL_SECONDS", 60),
        dolibarr_adapter_url=_env("NEXUS_DOLIBARR_ADAPTER_URL", "http://127.0.0.1:8121").rstrip("/"),
        gitea_adapter_url=_env("NEXUS_GITEA_ADAPTER_URL", "http://127.0.0.1:8122").rstrip("/"),
    )


def reset_settings_cache() -> None:
    """Used by tests after mutating the environment."""
    get_settings.cache_clear()


def require_dolibarr_read() -> DolibarrConfig:
    settings = get_settings().dolibarr
    if not settings.read_configured:
        raise ConfigError(
            "Dolibarr is not configured. Set DOLIBARR_BASE_URL and DOLIBARR_API_KEY."
        )
    return settings


def require_gitea_read() -> GiteaConfig:
    settings = get_settings().gitea
    if not settings.read_configured:
        raise ConfigError(
            "Gitea is not configured. Set GITEA_BASE_URL, GITEA_TOKEN, GITEA_OWNER and GITEA_REPO."
        )
    return settings


def require_dolibarr_write() -> DolibarrConfig:
    settings = get_settings().dolibarr
    if not settings.write_configured:
        raise ConfigError(
            "Dolibarr write credentials are not configured. Set DOLIBARR_WRITE_API_KEY."
        )
    if not settings.has_separate_write_credentials:
        raise ConfigError(
            "Dolibarr write credentials must be a dedicated execution user, separate from the read user."
        )
    return settings


def require_gitea_write() -> GiteaConfig:
    settings = get_settings().gitea
    if not settings.write_configured:
        raise ConfigError("Gitea write token is not configured. Set GITEA_WRITE_TOKEN.")
    if not settings.has_separate_write_credentials:
        raise ConfigError(
            "Gitea write token must be a dedicated execution token, separate from the read token."
        )
    return settings
