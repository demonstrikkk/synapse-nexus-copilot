"""Persistent MCP client sessions.

Used to verify and invoke the servers the Synapse CLI produced. Two transports
are supported and they are not interchangeable:

* ``hosted`` — the server was uploaded to the Synapse service. We launch the
  official ``@2ndbrainlabs-ai/synapse-mcp`` bridge, which authenticates with the
  Synapse API key, resolves the server definition from the cloud and forwards
  tool calls to ``ENDPOINT_BASE_URL``. This is the path that actually exercises
  the Synapse API key.
* ``local`` — the server was generated into this repository by
  ``synapse build --local`` and runs directly under the current interpreter.

All session work runs inside one long-lived coroutine on a private event-loop
thread. This matters: ``mcp`` (via anyio) binds its task groups and cancel
scopes to the task that opened the session, so opening a session in one task
and calling it from another makes ``list_tools``/``call_tool`` hang forever.

If a server fails to start, the error is returned verbatim. Nothing is emulated.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import shutil
import sys
import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple, Union


class MCPHubError(RuntimeError):
    pass


@dataclass(frozen=True)
class MCPServerSpec:
    """Everything needed to start one MCP server over stdio."""

    key: str
    label: str
    transport: str
    command: str
    args: Tuple[str, ...] = ()
    env: Dict[str, str] = field(default_factory=dict)
    server_id: str = ""

    @property
    def is_hosted(self) -> bool:
        return self.transport == "hosted"

    @property
    def default_timeout(self) -> float:
        # The hosted bridge may download/refresh the npm package on first start.
        return 180.0 if self.is_hosted else 60.0

    @classmethod
    def local(cls, server_path: str, env: Optional[Dict[str, str]] = None) -> "MCPServerSpec":
        path = str(server_path)
        return cls(
            key=path,
            label=path,
            transport="local",
            command=sys.executable,
            args=(path,),
            env=dict(env or {}),
        )

    @classmethod
    def hosted(
        cls,
        *,
        server_id: str,
        package: str,
        api_key: str,
        endpoint_base_url: str,
        env: Optional[Dict[str, str]] = None,
    ) -> "MCPServerSpec":
        command = shutil.which("npx") or shutil.which("npx.cmd") or "npx"
        process_env = {
            "SYNAPSE_SERVER_ID": server_id,
            "SYNAPSE_API_KEY": api_key,
            "ENDPOINT_BASE_URL": endpoint_base_url,
        }
        process_env.update(env or {})
        return cls(
            key=f"hosted:{server_id}",
            label=f"synapse://{server_id}",
            transport="hosted",
            command=command,
            args=("-y", package),
            env=process_env,
            server_id=server_id,
        )


ServerRef = Union[str, MCPServerSpec]


def as_spec(server: ServerRef, env: Optional[Dict[str, str]] = None) -> MCPServerSpec:
    spec = server if isinstance(server, MCPServerSpec) else MCPServerSpec.local(server)
    if env:
        spec = replace(spec, env={**spec.env, **env})
    return spec


class MCPHub:
    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._jobs: Optional[asyncio.Queue] = None
        self._ready = threading.Event()
        self._sessions: Dict[str, Dict[str, Any]] = {}
        self._thread = threading.Thread(target=self._run_loop, name="nexus-mcp-hub", daemon=True)
        self._thread.start()
        if not self._ready.wait(10):
            raise MCPHubError("MCP hub event loop did not start")

    # ------------------------------------------------------------- loop plumbing
    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._jobs = asyncio.Queue()
        self._ready.set()
        self._loop.run_until_complete(self._serve())

    async def _serve(self) -> None:
        """Own every session and execute all commands in this one task."""
        assert self._jobs is not None
        while True:
            job = await self._jobs.get()
            if job is None:
                break
            fn, future = job
            if future.cancelled():
                continue
            try:
                future.set_result(await fn())
            except BaseException as exc:  # noqa: BLE001 - delivered to the waiting caller
                # CancelledError is a BaseException, not an Exception. If it
                # escapes here it kills this task and every open session with
                # it, so it must be forwarded like any other failure.
                if not future.cancelled():
                    future.set_exception(exc)

    def _submit(self, fn: Callable[[], Awaitable[Any]], timeout: float) -> Any:
        assert self._jobs is not None
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._loop.call_soon_threadsafe(self._jobs.put_nowait, (fn, future))
        return future.result(timeout=timeout)

    # ------------------------------------------------------------------ sessions
    async def _open(self, spec: MCPServerSpec) -> Dict[str, Any]:
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        process_env = os.environ.copy()
        process_env.setdefault("PYTHONPATH", str(Path(__file__).resolve().parents[2]))
        process_env.update(spec.env)
        params = StdioServerParameters(command=spec.command, args=list(spec.args), env=process_env)
        stack = AsyncExitStack()
        try:
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except Exception:
            await stack.aclose()
            raise
        return {"stack": stack, "session": session, "spec": spec}

    async def _get_session(self, spec: MCPServerSpec) -> Dict[str, Any]:
        cached = self._sessions.get(spec.key)
        if cached:
            return cached
        opened = await self._open(spec)
        self._sessions[spec.key] = opened
        return opened

    async def _list_tools(self, spec: MCPServerSpec) -> List[Dict[str, Any]]:
        session = (await self._get_session(spec))["session"]
        listed = await session.list_tools()
        return [
            {
                "name": tool.name,
                "description": tool.description or "",
                "inputSchema": getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {},
            }
            for tool in listed.tools
        ]

    async def _call_tool(
        self,
        spec: MCPServerSpec,
        tool_name: str,
        arguments: Dict[str, Any],
    ) -> Dict[str, Any]:
        session = (await self._get_session(spec))["session"]
        result = await session.call_tool(tool_name, arguments or {})
        content = []
        for block in getattr(result, "content", []) or []:
            text = getattr(block, "text", None)
            if text is not None:
                try:
                    content.append(json.loads(text))
                except ValueError:
                    content.append(text)
            else:
                content.append(str(block))
        return {
            "isError": bool(getattr(result, "isError", False)),
            "content": content,
            "structured": getattr(result, "structuredContent", None),
        }

    async def _close_all(self) -> None:
        # anyio task groups opened in one task must be exited in reverse order.
        # Both MCP sessions are opened by the same hub task, so closing them in
        # insertion order cancels a scope that still has a newer scope open
        # inside it and tears the hub task down with a CancelledError.
        for entry in reversed(list(self._sessions.values())):
            try:
                await entry["stack"].aclose()
            except BaseException:  # noqa: BLE001 - a broken session must not block the rest
                pass
        self._sessions.clear()

    # -------------------------------------------------------------------- public
    def list_tools(
        self, server: ServerRef, env: Optional[Dict[str, str]] = None, timeout: Optional[float] = None
    ) -> List[Dict[str, Any]]:
        spec = as_spec(server, env)
        if spec.transport == "local" and not Path(spec.key).exists():
            raise MCPHubError(f"MCP server file not found: {spec.key}")
        try:
            return self._submit(lambda: self._list_tools(spec), timeout=timeout or spec.default_timeout)
        except Exception as exc:
            raise MCPHubError(f"Could not start MCP server {spec.label}: {exc}") from exc

    def call_tool(
        self,
        server: ServerRef,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        spec = as_spec(server, env)
        if spec.transport == "local" and not Path(spec.key).exists():
            raise MCPHubError(f"MCP server file not found: {spec.key}")
        try:
            return self._submit(
                lambda: self._call_tool(spec, tool_name, arguments or {}),
                timeout=timeout or spec.default_timeout,
            )
        except Exception as exc:
            raise MCPHubError(f"MCP tool {tool_name} failed: {exc}") from exc

    def close_all(self) -> None:
        try:
            self._submit(self._close_all, timeout=20)
        except Exception:
            pass

    def restart(self, server: ServerRef) -> None:
        spec = as_spec(server)

        async def _restart() -> None:
            entry = self._sessions.pop(spec.key, None)
            if entry:
                try:
                    await entry["stack"].aclose()
                except Exception:
                    pass

        try:
            self._submit(_restart, timeout=20)
        except Exception:
            pass


_hub: Optional[MCPHub] = None
_lock = threading.Lock()


def get_hub() -> MCPHub:
    global _hub
    if _hub is None:
        with _lock:
            if _hub is None:
                _hub = MCPHub()
    return _hub
