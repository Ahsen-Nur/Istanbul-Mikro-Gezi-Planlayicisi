"""MCP araçlarını keşfetmek ve komut satırından çağırmak için küçük istemci."""

import argparse
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER_ENV = (
    "ORS_API_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_PORT",
    "OSM_OVERPASS_URL", "OSM_NOMINATIM_URL",
)


@asynccontextmanager
async def mcp_session():
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env={name: os.environ[name] for name in SERVER_ENV if name in os.environ},
        cwd=str(Path(__file__).resolve().parents[1]),
    )
    async with (
        stdio_client(server) as (incoming, outgoing),
        ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=30)) as session,
    ):
        await session.initialize()
        yield session


async def run(tool_name: str | None, arguments: dict) -> int:
    async with mcp_session() as session:
        tools = (await session.list_tools()).tools
        if tool_name is None:
            print(json.dumps([tool.model_dump(mode="json", exclude_none=True) for tool in tools], ensure_ascii=False, indent=2))
            return 0
        if tool_name not in {tool.name for tool in tools}:
            print("Bu araç sunucuda keşfedilmedi.", file=sys.stderr)
            return 2

        reply = await session.call_tool(tool_name, arguments)
        payload = reply.structuredContent
        if payload is None:
            payload = [block.model_dump(mode="json") for block in reply.content]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return int(reply.isError)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", nargs="?", help="Araç adı. Boş bırakıldığında araçlar listelenir.")
    parser.add_argument("arguments", nargs="?", default="{}", help="Araç parametrelerini içeren JSON nesnesi.")
    options = parser.parse_args()
    try:
        arguments = json.loads(options.arguments)
    except json.JSONDecodeError:
        parser.error("Parametreler geçerli JSON olmalıdır.")
    if not isinstance(arguments, dict):
        parser.error("Parametreler JSON nesnesi olmalıdır.")
    sys.exit(asyncio.run(run(options.tool, arguments)))


if __name__ == "__main__":
    main()
