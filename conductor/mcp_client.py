"""MCP client: connects to specialist servers, lists tools, calls them.

The Conductor routes to specialists by reading tool descriptions, not by
hard-coded equipment names. See docs/conductor.md §2.
"""
from __future__ import annotations


class McpClient:
    """TODO(mcp_client): list_tools() / call_tool() with retries and
    structured error objects (no stack traces)."""

    def __init__(self, servers: dict[str, str]) -> None:
        """servers: agent name -> server command/path (from .env)."""
        raise NotImplementedError

    def list_tools(self) -> list[dict]:
        """All tools with names and descriptions (routing input)."""
        raise NotImplementedError

    def call(self, server: str, tool: str, args: dict) -> dict:
        raise NotImplementedError
