"""The Bid Leveler server exposes the five documented tools."""
import asyncio

from agents.bid_leveler.server import mcp


def test_five_tools() -> None:
    names = {t.name for t in asyncio.run(mcp.list_tools())}
    assert names == {"build_checklist", "map_bid", "level_bids", "draft_clarifications", "explain_ranking"}
