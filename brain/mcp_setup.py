"""Print a local Cortex config or check the exact launcher over MCP."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from brain.db import DEFAULT_DB_PATH

NAME = "cortex"
ARGS = (["-I", "-m", "cortex_launch"] if "site-packages" in Path(__file__).parts
        else ["-m", "brain.server"])
TOOLS = {"recall", "remember", "handoff", "forget", "list_projects", "purge_expired"}


def config(client: str, executable: str, env: dict[str, str]) -> str:
    if client == "codex":
        return "\n".join([
            f"[mcp_servers.{NAME}]",
            f"command = {json.dumps(executable, ensure_ascii=False)}",
            f"args = {json.dumps(ARGS)}",
            "",
            f"[mcp_servers.{NAME}.env]",
            *(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in env.items()),
        ])
    if client.startswith("opencode"):
        entry = {NAME: {"type": "local", "command": [executable, *ARGS], "environment": env}}
        return json.dumps({"mcp": {"servers": entry} if client.endswith("v2") else entry}, indent=2)
    entry = {"command": executable, "args": ARGS, "env": env}
    if client == "claude":
        entry["type"] = "stdio"
    return json.dumps({"mcpServers": {NAME: entry}}, indent=2)


async def check(executable: str, env: dict[str, str]):
    transport = StdioTransport(executable, ARGS, env={**os.environ, **env})
    async with Client(transport, timeout=30) as client:
        names = {tool.name for tool in await client.list_tools()}
        if missing := TOOLS - names:
            raise RuntimeError(f"Missing tools: {', '.join(sorted(missing))}")
        result = await client.call_tool("recall", {"token_budget": 160})
        payload = "\n".join(item.text for item in result.content if item.type == "text")
        if len(payload.encode("utf-8")) > 160:
            raise RuntimeError("Recall exceeded the 160-byte smoke-test cap")
    print(f"MCP launched. Tools discovered: {', '.join(sorted(TOOLS))}. Recall passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=["codex", "claude", "antigravity", "opencode-v1", "opencode-v2", "check"])
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--db", type=Path, default=Path(os.environ.get("CORTEX_DB_PATH") or DEFAULT_DB_PATH))
    args = parser.parse_args()
    if not args.workspace.is_dir():
        parser.error("--workspace must be an existing folder")
    env = {
        "CORTEX_REPO_PATH": str(args.workspace.resolve()),
        "CORTEX_DB_PATH": str(args.db.expanduser().resolve()),
        "PYTHONIOENCODING": "utf-8",
    }
    if args.client == "check":
        asyncio.run(check(sys.executable, env))
    else:
        print(config(args.client, sys.executable, env))


if __name__ == "__main__":
    main()
