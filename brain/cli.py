"""Terminal client and user-scoped registration for local Cortex MCP."""
import argparse
import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import sys


def server_command():
    return [sys.executable, "-I", str(Path(__file__).resolve()), "serve"]


def registration(client):
    commands = {
        "codex": ["mcp", "add", "cortex", "--"],
        "claude": ["mcp", "add", "--scope", "user", "--transport", "stdio", "cortex", "--"],
        "opencode": ["mcp", "add", "--global", "cortex", "--"],
    }
    return [client, *commands[client], *server_command()]


async def request(folder, query, projects, listing):
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    exe, *args = server_command()
    transport = StdioTransport(exe, args, cwd=str(folder), env=dict(os.environ))
    async with Client(transport, timeout=30) as client:
        if listing:
            result = await client.call_tool("list_projects", {"include_paths": True})
        else:
            result = await client.call_tool("recall", {
                "repo_path": str(folder), "query": query, "projects": projects,
            })
        return result.content[0].text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("serve", help="Start the stdio MCP server")
    commands.add_parser("projects", help="List project tags")
    recall = commands.add_parser("recall", help="Read memory for the current project")
    recall.add_argument("query")
    recall.add_argument("--project", action="append", default=[])
    connect = commands.add_parser("connect", help="Register Cortex once for a new CLI client")
    connect.add_argument("client", choices=["codex", "claude", "opencode"])
    connect.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    if args.action == "serve":
        os.environ.update(CORTEX_SHARED="1", CORTEX_REQUIRE_PATH="1")
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        if "site-packages" in Path(__file__).parts:
            from cortex_launch import main as serve
            sys.argv[1:] = ["server"]
        else:
            from brain.server import main as serve
        serve()
    elif args.action == "connect":
        command = registration(args.client)
        if args.preview:
            print(subprocess.list2cmdline(command))
            return
        exe = shutil.which(args.client)
        if not exe:
            parser.error(f"{args.client} is missing from PATH")
        sys.exit(subprocess.run([exe, *command[1:]]).returncode)
    else:
        try:
            print(asyncio.run(request(Path.cwd().resolve(), getattr(args, "query", ""),
                                      getattr(args, "project", []), args.action == "projects")))
        except Exception as exc:
            parser.error(f"MCP request failed: {exc}")


if __name__ == "__main__":
    main()
