"""A separate MCP client calling a specialist directly (no Conductor).

Run from the repo folder:  python scripts/mcp_client_demo.py
Uses the Delay Watchdog, which needs no API key.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def main() -> None:
    state = tempfile.mkdtemp()
    env = dict(os.environ, KAYA_DB_PATH=f"{state}/demo.db", KAYA_LOG_PATH=f"{state}/demo.jsonl",
               KAYA_PROJECT_DIR=str(ROOT / "data/project_alpha"))
    server = StdioServerParameters(command=sys.executable, args=["-m", "agents.watchdog.server"], cwd=str(ROOT), env=env)
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            print("tools:", ", ".join(t.name for t in (await session.list_tools()).tools))
            calls = [
                ("load_scenario", {"job_id": "client-demo", "scenario_path": "events/s10_slip_chain.json"}),
                ("advance_clock", {"job_id": "client-demo", "days": 2}),
                ("list_risks", {"job_id": "client-demo"}),
            ]
            for name, args in calls:
                reply = await session.call_tool(name, args)
                data = json.loads(reply.content[0].text)
                if name == "advance_clock":
                    data = [{k: m[k] for k in ("po", "step", "status")} for m in data["new_actions"]]
                print(f"\n{name} -> {json.dumps(data, indent=1)}")


if __name__ == "__main__":
    asyncio.run(main())
