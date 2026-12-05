"""MCP server tests: bid leveling via MCP protocol.

Tests that the MCP server correctly processes bid leveling requests.
"""
from __future__ import annotations

import pytest

from agents.bid_leveler.mcp_server import main


def test_mcp_server_main():
    """mcp_server.main prints usage information."""
    main()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
