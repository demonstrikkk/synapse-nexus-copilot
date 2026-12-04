"""Real Synapse CLI runner.

This module never emulates the CLI. If the executable is missing, the provider
is not configured, or the build fails, it returns a failed result with the real
stdout/stderr and records it. Nothing is invented.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..config import SynapseCLIConfig, get_settings
from ..control_db import utc_now
from ..persistence import repository


class SynapseCLIError(RuntimeError):
    pass


@dataclass(frozen=True)
class CommandResult:
    argv: List[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: float

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


def _wrap_executable(executable: str) -> List[str]:
    suffix = Path(executable).suffix.lower()
    if suffix == ".ps1":
        return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable]
    if suffix in {".cmd", ".bat"}:
        return ["cmd.exe", "/c", executable]
    return [executable]


# Flags whose following argument is a credential. Build metadata is persisted in
# the control database and rendered in the UI, so the value must never be stored.
_SECRET_FLAGS = {"--llm-api-key", "--api-key", "--token", "--password", "--secret"}


def redact_argv(argv: List[str]) -> List[str]:
    """Return ``argv`` with credential values replaced by ``***``."""
    redacted: List[str] = []
    hide_next = False
    for item in argv:
        if hide_next:
            redacted.append("***")
            hide_next = False
            continue
        redacted.append(item)
        hide_next = item in _SECRET_FLAGS
    return redacted


def _run(argv: List[str], cwd: Optional[Path] = None, timeout: int = 120, env: Optional[Dict[str, str]] = None) -> CommandResult:
    started = time.perf_counter()
    process_env = os.environ.copy()
    if env:
        process_env.update(env)
    try:
        completed = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=process_env,
            shell=False,
        )
        return CommandResult(
            argv=argv,
            exit_code=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            argv=argv,
            exit_code=124,
            stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
            stderr=f"Timed out after {timeout}s",
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
    except FileNotFoundError as exc:
        return CommandResult(argv=argv, exit_code=127, stdout="", stderr=str(exc), duration_ms=0.0)


class SynapseCLI:
    def __init__(self, config: Optional[SynapseCLIConfig] = None):
        self.config = config or get_settings().synapse
        self.executable = self.config.executable

    @property
    def available(self) -> bool:
        return bool(self.executable) and Path(self.executable).exists()

    def _require(self) -> List[str]:
        if not self.available:
            raise SynapseCLIError(
                "Synapse CLI not found. Install it with `npm install -g @2ndbrainlabs-ai/synapse-cli` "
                "or set SYNAPSE_CLI_PATH."
            )
        return _wrap_executable(self.executable)

    def version(self) -> CommandResult:
        return _run(self._require() + ["--version"], timeout=30)

    def config_text(self) -> CommandResult:
        return _run(self._require() + ["config"], timeout=30)

    def info_text(self, cwd: Optional[Path] = None) -> CommandResult:
        return _run(self._require() + ["info"], cwd=cwd, timeout=45)

    def model_text(self) -> CommandResult:
        return _run(self._require() + ["model"], timeout=30)

    def build_help(self) -> CommandResult:
        return _run(self._require() + ["build", "--help"], timeout=30)

    def diagnostics(self) -> Dict[str, Any]:
        if not self.available:
            return {
                "available": False,
                "executable": self.executable,
                "error": "Synapse CLI not found on PATH.",
            }
        version = self.version()
        config = self.config_text()
        model = self.model_text()
        return {
            "available": version.ok,
            "executable": self.executable,
            "version": (version.stdout.strip().splitlines() or [""])[0],
            "version_exit_code": version.exit_code,
            "config_exit_code": config.exit_code,
            "config_text": config.stdout.strip()[:4000],
            "model_exit_code": model.exit_code,
            "model_text": model.stdout.strip()[:4000],
            "provider": self.config.provider,
            "model": self.config.model,
        }

    # ------------------------------------------------------------- generation
    def build(
        self,
        *,
        integration_id: str,
        project_dir: str,
        mode: str,
        server_name: str,
        base_url: str = "",
        query: str = "",
        endpoints: Optional[List[str]] = None,
        discover: bool = False,
        local: bool = True,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run a real `synapse build` and persist the outcome.

        ``mode`` is ``auto`` or ``custom``. Auto requires ``base_url``.
        """
        project = Path(project_dir).resolve()
        if not project.is_dir():
            raise SynapseCLIError(f"Synapse project directory does not exist: {project}")
        if mode not in {"auto", "custom"}:
            raise SynapseCLIError("mode must be 'auto' or 'custom'")
        if mode == "auto" and not base_url:
            raise SynapseCLIError("Auto mode needs the deployed base URL of the adapter/API.")
        if mode == "custom" and not query.strip():
            raise SynapseCLIError("Custom mode needs a workflow query.")

        argv = self._require() + ["build"]
        if local:
            argv += ["--local", "--provider", provider or self.config.provider]
            chosen_model = model if model is not None else self.config.model
            if chosen_model:
                argv += ["--model", chosen_model]
            if self.config.llm_base_url:
                argv += ["--llm-base-url", self.config.llm_base_url]
            if self.config.llm_api_key:
                argv += ["--llm-api-key", self.config.llm_api_key]
        if mode == "auto":
            argv += ["--auto"]
            if endpoints:
                argv += ["--endpoints", ",".join(endpoints)]
            else:
                argv += ["--all-endpoints"]
            argv += ["--base-url", base_url, "--server-name", server_name]
        else:
            argv += ["--custom", "-q", query]
        if discover:
            argv += ["--discover"]
        argv += ["--max-time", str(max(1, self.config.build_timeout_seconds // 60))]

        started_at = utc_now()
        since = time.time() - 2
        result = _run(argv, cwd=project, timeout=self.config.build_timeout_seconds)
        finished_at = utc_now()
        transport = "local" if local else "hosted"
        server_id = "" if local else _parse_hosted_server_id(result.stdout)
        generated = _find_generated_server(project, since, result.stdout) if local else None
        cli_version = (self.version().stdout.strip().splitlines() or [""])[0] if self.available else ""

        # A successful CLI build and a ready MCP server are two different facts.
        # Keep both, and never report READY when the tool contract could not be
        # read.
        build_succeeded = bool(
            result.ok and (server_id if transport == "hosted" else generated)
        )
        tool_error = ""
        tools: List[Dict[str, Any]] = []
        tool_store = ""
        if build_succeeded and transport == "local" and generated:
            _apply_python311_compat(generated)
            server_env = {"ENDPOINT_BASE_URL": base_url} if base_url else None
            tools, tool_error = list_tools_with_error(generated, timeout=30, env=server_env)
            tool_store = str(generated)
        elif build_succeeded and transport == "hosted" and server_id:
            spec = self._hosted_spec(server_id, base_url)
            if spec is None:
                tool_error = "The Synapse API key is not configured, so the hosted MCP server cannot be reached."
            else:
                try:
                    from .mcp_hub import get_hub

                    tools = get_hub().list_tools(
                        spec, timeout=get_settings().synapse_mcp.connect_timeout_seconds
                    )
                except Exception as exc:  # recorded, never hidden
                    tool_error = f"hosted tool discovery failed: {exc}"
                tool_store = f"synapse://{server_id}"
        mcp_ready = bool(build_succeeded and tools)

        if not result.ok:
            status = "FAILED"
        elif not build_succeeded:
            status = "NO_SERVER_ID" if transport == "hosted" else "NO_ARTIFACT"
        elif not mcp_ready:
            status = "MCP_NOT_READY"
        else:
            status = "SUCCEEDED"

        stored_stderr = result.stderr
        if tool_error:
            stored_stderr = (stored_stderr + f"\n[nexus] {tool_error}").strip()

        build_id = repository.record_synapse_build(
            integration_id=integration_id,
            cli_version=cli_version,
            mode=mode,
            provider=(provider or self.config.provider) if local else "synapse-hosted",
            model=(model if model is not None else self.config.model) if local else "",
            project_dir=str(project),
            server_name=server_name,
            status=status,
            exit_code=result.exit_code,
            generated_path=str(generated) if generated else None,
            stdout=result.stdout,
            stderr=stored_stderr,
            started_at=started_at,
            finished_at=finished_at,
            metadata={
                "argv": redact_argv(argv),
                "duration_ms": result.duration_ms,
                "discover": discover,
                "transport": transport,
                "server_id": server_id,
                "server_name": server_name,
                "endpoint_base_url": base_url,
                "synapse_session": _parse_session(result.stdout),
                "build_succeeded": build_succeeded,
                "mcp_ready": mcp_ready,
                "tool_error": tool_error,
                "tool_count": len(tools),
            },
        )

        adoption: Optional[Dict[str, Any]] = None
        if tools:
            from .orchestration.capabilities import known_capability_ids

            repository.record_generated_tools(build_id, tool_store, tools)
            adoption = repository.adopt_capabilities(
                integration_id=integration_id,
                build_id=build_id,
                tools=tools,
                provenance="synapse_hosted_mcp" if transport == "hosted" else "mcp_stdio_tool",
                known_capability_ids=known_capability_ids(),
            )

        return {
            "build_id": build_id,
            "integration_id": integration_id,
            "status": status,
            "build_succeeded": build_succeeded,
            "mcp_ready": mcp_ready,
            "tool_error": tool_error,
            "capability_adoption": adoption,
            "transport": transport,
            "server_id": server_id,
            "server_name": server_name,
            "exit_code": result.exit_code,
            "argv": redact_argv(argv),
            "stdout": result.stdout[-20000:],
            "stderr": stored_stderr[-20000:],
            "duration_ms": result.duration_ms,
            "generated_path": str(generated) if generated else None,
            "tools": tools,
            "tool_count": len(tools),
        }

    def _hosted_spec(self, server_id: str, endpoint_base_url: str):
        mcp = get_settings().synapse_mcp
        if not mcp.api_key:
            return None
        from .mcp_hub import MCPServerSpec

        return MCPServerSpec.hosted(
            server_id=server_id,
            package=mcp.package,
            api_key=mcp.api_key,
            endpoint_base_url=endpoint_base_url,
        )


def _apply_python311_compat(server_path: Path) -> bool:
    """Fix nested same-type quotes in generated f-strings for Python < 3.12.

    The Synapse auto generator emits ``f"{os.environ["X"]}/path"``, which is only
    valid on Python 3.12+. We own the generated file, so normalise it to single
    quotes inside the expression. Returns True when the file was changed.
    """
    try:
        text = server_path.read_text(encoding="utf-8")
    except OSError:
        return False
    patched = text.replace('os.environ["ENDPOINT_BASE_URL"]', "os.environ['ENDPOINT_BASE_URL']")
    if patched == text:
        return False
    server_path.write_text(patched, encoding="utf-8")
    return True


_SERVER_ID_RE = re.compile(r"server_id\s*=\s*([0-9a-fA-F-]{36})")
_SERVER_ID_JSON_RE = re.compile(r'"SYNAPSE_SERVER_ID"\s*:\s*"([^"]+)"')
_SESSION_RE = re.compile(r"Session\s+(sess_[A-Za-z0-9_]+)")


def _parse_hosted_server_id(stdout: str) -> str:
    """Read the server id Synapse assigned to an uploaded MCP server."""
    text = stdout or ""
    match = _SERVER_ID_RE.search(text) or _SERVER_ID_JSON_RE.search(text)
    return match.group(1) if match else ""


def _parse_session(stdout: str) -> str:
    match = _SESSION_RE.search(stdout or "")
    return match.group(1) if match else ""


def _reported_output(stdout: str) -> Optional[str]:
    """Extract the artifact filename Synapse reported it wrote."""
    for line in (stdout or "").splitlines():
        match = re.match(r"\s*Output\s+(\S+\.py)\s*$", line)
        if match:
            return match.group(1)
    return None


def _find_generated_server(project: Path, since_ts: float, stdout: str = "") -> Optional[Path]:
    reported = _reported_output(stdout)
    if reported:
        candidate = project / reported
        if candidate.is_file():
            return candidate
    candidates = [
        path
        for path in project.rglob("*.py")
        if path.is_file()
        and path.stat().st_mtime >= since_ts
        and path.name.endswith("_server.py")
        and ".synapse" not in path.parts
        and "__pycache__" not in path.parts
    ]
    if candidates:
        return max(candidates, key=lambda p: p.stat().st_mtime)
    # A repeat build with unchanged endpoints is an idempotent no-op: the CLI
    # exits 0 and leaves the existing server in place. Reuse it rather than
    # reporting a false NO_ARTIFACT.
    existing = [
        path
        for path in project.rglob("*_server.py")
        if path.is_file()
        and ".synapse" not in path.parts
        and "__pycache__" not in path.parts
    ]
    if not existing:
        return None
    return max(existing, key=lambda p: p.stat().st_mtime)


def count_declared_tools(server_path: Path) -> int:
    try:
        text = server_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    return len(re.findall(r"@mcp\.tool\b", text))


async def _list_tools_async(server_path: Path, timeout: float, env_extra: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = os.environ.copy()
    env.setdefault("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
    if env_extra:
        env.update(env_extra)
    params = StdioServerParameters(command=sys.executable, args=[str(server_path)], env=env)
    async with asyncio.timeout(timeout):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                listed = await session.list_tools()
                return [
                    {
                        "name": tool.name,
                        "description": tool.description or "",
                        "inputSchema": getattr(tool, "inputSchema", None)
                        or getattr(tool, "input_schema", None)
                        or {},
                    }
                    for tool in listed.tools
                ]


def list_tools_sync(
    server_path: Path, timeout: float = 30.0, env: Optional[Dict[str, str]] = None
) -> List[Dict[str, Any]]:
    """Start the generated server over stdio and read its real tool list."""
    tools, _ = list_tools_with_error(server_path, timeout, env)
    return tools


def list_tools_with_error(
    server_path: Path, timeout: float = 30.0, env: Optional[Dict[str, str]] = None
) -> tuple[List[Dict[str, Any]], str]:
    """Read the real tool list and return the failure reason instead of hiding it."""
    try:
        return asyncio.run(_list_tools_async(server_path, timeout, env)), ""
    except Exception as exc:  # noqa: BLE001 - the caller persists the real error
        return [], f"local tool discovery failed: {exc}"


def find_cli() -> Optional[str]:
    for candidate in ("synapse", "synapse.cmd", "synapse.exe", "synapse.ps1"):
        found = shutil.which(candidate)
        if found:
            return found
    return None
