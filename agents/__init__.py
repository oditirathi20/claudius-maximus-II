"""Specialist MCP servers.

One server per specialist; tool names are verbs; every tool has a clear
description (the Conductor routes by description). Inputs/outputs are
Pydantic-validated JSON; errors are structured error objects, never stack
traces. See docs/shared_infrastructure.md §11.
"""
