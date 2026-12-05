"""MCP client: connects to specialist servers, lists tools, calls them.

The Conductor routes to specialists by reading tool descriptions, not by
hard-coded equipment names. See docs/conductor.md §2.

Transport is the real MCP stdio protocol (``mcp`` package). Each call opens a
short-lived session and always tears the subprocess down again, so a crashed
specialist can never leak a zombie. Tool discovery is cached per client.

Supports retries with exponential backoff and structured error handling (no
stack traces reach the caller).
"""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]


class StructuredError(Exception):
    """Structured error from MCP call (no stack trace)."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        self.code = code
        self.message = message
        self.details = details or {}
        super().__init__(f"{code}: {message}")

    def __str__(self) -> str:
        if self.details:
            return f"{self.code}: {self.message} ({self.details})"
        return f"{self.code}: {self.message}"


def _server_params(command: str, env: dict[str, str] | None = None, cwd: str | None = None):
    """Turn a config string into ``StdioServerParameters``.

    Accepted forms (``.env`` examples):
      - ``agents/bid_leveler/server.py``      (run with the current Python)
      - ``python -m agents.bid_leveler.server``
      - ``python /path/to/server.py --flag``
    """
    from mcp import StdioServerParameters

    parts = shlex.split(command or "")
    if not parts:
        raise StructuredError("BAD_CONFIG", f"empty MCP server command: {command!r}")

    if len(parts) == 1 and parts[0].endswith(".py"):
        cmd, args = sys.executable, [parts[0]]
    elif parts[0].endswith(".py"):
        cmd, args = sys.executable, parts
    else:
        cmd, args = parts[0], parts[1:]

    merged_env = dict(os.environ)
    if env:
        merged_env.update({k: str(v) for k, v in env.items()})
    # Make ``python -m agents...`` work no matter the caller's cwd.
    merged_env.setdefault("PYTHONPATH", str(REPO_ROOT))
    return StdioServerParameters(
        command=cmd,
        args=args,
        env=merged_env,
        cwd=cwd or str(REPO_ROOT),
    )


def _payload(result: Any) -> Any:
    """Normalise a ``CallToolResult`` into the specialist's JSON value."""
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        # FastMCP wraps a dict return in {"result": ...} in some versions.
        if isinstance(structured, dict) and set(structured) == {"result"}:
            return structured["result"]
        return structured

    texts: list[str] = []
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None)
        if text is not None:
            texts.append(text)
    joined = "\n".join(texts)
    if not joined:
        return {}
    try:
        return json.loads(joined)
    except (TypeError, ValueError):
        return joined


def _tool_error(result: Any) -> str | None:
    if not getattr(result, "isError", False):
        return None
    text = ""
    for block in getattr(result, "content", []) or []:
        text = getattr(block, "text", None) or ""
        if text:
            break
    return text or "tool reported an error"


class McpClient:
    """MCP client for connecting to specialist servers."""

    def __init__(
        self,
        servers: dict[str, str],
        env: dict[str, str] | None = None,
        cwd: str | None = None,
    ) -> None:
        """
        Initialize the client.

        Args:
            servers: dict mapping agent name to server command/path from .env.
                     e.g. {"bid_leveler": "agents/bid_leveler/server.py"}
            env: extra environment variables passed to every server process
                 (e.g. KAYA_PROJECT_DIR).
            cwd: working directory for server processes (default: repo root).
        """
        self.servers = dict(servers)
        self.env = dict(env or {})
        self.cwd = cwd
        self._tool_cache: dict[str, list[dict]] = {}
        self.errors: dict[str, str] = {}

    # ------------------------------------------------------------ discovery

    def _params(self, server: str):
        if server not in self.servers:
            raise StructuredError("NOT_FOUND", f"Unknown server: {server}")
        return _server_params(self.servers[server], self.env, self.cwd)

    async def _list_tools_async(self, server: str, timeout: float) -> list[dict]:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        params = self._params(server)
        async with stdio_client(params) as (read, write):
            async with ClientSession(
                read, write, read_timeout_seconds=timedelta(seconds=timeout)
            ) as session:
                await session.initialize()
                result = await session.list_tools()
                tools = []
                for tool in result.tools:
                    tools.append(
                        {
                            "server": server,
                            "tool_name": tool.name,
                            "description": tool.description or "",
                            "inputSchema": tool.inputSchema or {"type": "object", "properties": {}},
                        }
                    )
                return tools

    def list_tools(self, server: str | None = None, *, use_cache: bool = True) -> list[dict]:
        """
        List tools from one server, or from every configured server.

        Returns:
            List of dicts with keys: server, tool_name, description, inputSchema
        """
        if server is not None:
            if use_cache and server in self._tool_cache:
                return list(self._tool_cache[server])
            targets = [server]
        else:
            targets = list(self.servers)

        all_tools: list[dict] = []
        for name in targets:
            try:
                tools = asyncio.run(
                    asyncio.wait_for(self._list_tools_async(name, timeout=20.0), timeout=25.0)
                )
            except Exception as exc:  # unavailable server must not kill the run
                self.errors[name] = f"{type(exc).__name__}: {exc}"
                continue
            self.errors.pop(name, None)
            self._tool_cache[name] = tools
            all_tools.extend(tools)

        if server is not None and use_cache:
            self._tool_cache.setdefault(server, all_tools)
        return all_tools

    # ---------------------------------------------------------------- calls

    async def _call_async(
        self, server: str, tool: str, args: dict, timeout: float
    ) -> Any:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client

        params = self._params(server)
        async with stdio_client(params) as (read, write):
            async with ClientSession(
                read, write, read_timeout_seconds=timedelta(seconds=timeout)
            ) as session:
                await session.initialize()
                return await session.call_tool(tool, arguments=args)

    def call(
        self,
        server: str,
        tool: str,
        args: dict,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff: float = 1.0,
    ) -> dict:
        """
        Call a tool on a server, retrying transient transport failures.

        Returns:
            Dict with keys: result, error (None on success), retry_count.
            Tool-level errors are returned (``error`` set) so the executor can
            verify and escalate them; transport errors raise StructuredError
            after all retries.

        Raises:
            StructuredError: If the tool call fails after all retries.
        """
        if server not in self.servers:
            raise StructuredError("NOT_FOUND", f"Unknown server: {server}")

        last_exc: Exception | None = None
        attempts = max(1, int(max_retries))
        for attempt in range(attempts):
            try:
                result = asyncio.run(
                    asyncio.wait_for(
                        self._call_async(server, tool, args, timeout),
                        timeout=timeout + 5.0,
                    )
                )
            except Exception as exc:
                last_exc = exc
                if attempt < attempts - 1:
                    import time as _time

                    _time.sleep(backoff * (2 ** attempt))
                    continue
                break

            err = _tool_error(result)
            if err is not None:
                return {
                    "result": None,
                    "error": {"type": "ToolError", "message": err, "tool": tool},
                    "retry_count": attempt,
                }
            return {"result": _payload(result), "error": None, "retry_count": attempt}

        raise StructuredError(
            "CALL_FAILED",
            f"{server}.{tool} failed after {attempts} attempts",
            {"last_error": f"{type(last_exc).__name__}: {last_exc}"},
        )
