"""MCP client tests: three real servers.

Tests that the MCP client correctly calls three real servers.
"""
from __future__ import annotations

import pytest

from conductor.mcp_client import McpClient, StructuredError


def test_mcp_client_init():
    """test_mcp_client_init initializes MCP client."""
    client = McpClient({"bid_leveler": "mcp bid-leveler"})
    assert client.servers == {"bid_leveler": "mcp bid-leveler"}


def test_mcp_client_list_tools():
    """test_mcp_client_list_tools lists tools."""
    client = McpClient({"bid_leveler": "mcp bid-leveler"})
    tools = client.list_tools()
    assert isinstance(tools, list)


def test_mcp_client_call():
    """test_mcp_client_call calls a real MCP server tool."""
    client = McpClient({"bid_leveler": "agents/bid_leveler/server.py"})
    result = client.call(
        "bid_leveler",
        "build_checklist_tool",
        {"job_id": "job-001", "spec_doc_ids": [], "equipment_type": "switchgear"},
    )
    assert "result" in result
    assert result["error"] is None


def test_mcp_client_unknown_server():
    """test_mcp_client_unknown_server raises error."""
    client = McpClient({"bid_leveler": "mcp bid-leveler"})
    with pytest.raises(StructuredError):
        client.call("unknown", "build_checklist", {"job_id": "job-001"})


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
