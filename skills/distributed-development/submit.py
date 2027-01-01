"""Submit an explicit goal manifest over MCP before starting coordinator work."""
import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def submit(manifest):
    if not manifest.get("job_id") or not manifest.get("workers"):
        raise ValueError("Specify job_id and workers")
    server = Path(__file__).resolve().parents[2] / "ide_mcp.py"
    params = StdioServerParameters(command=sys.executable, args=[str(server)], env=dict(os.environ))
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("orchestrate_goal", manifest)
        if result.isError or not result.structuredContent:
            raise RuntimeError("Submission unconfirmed. Inspect job_status before retrying.")
        print(json.dumps(result.structuredContent))


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(submit(json.load(sys.stdin)), timeout=30))
