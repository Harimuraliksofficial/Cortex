"""Run the judge demo locally with two independent MCP stdio sessions."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from brain.projects import project_database
from brain.git_context import get_git_context
from scripts.mcp_setup import TOOLS

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "demo" / "index.html"
QUERY = "ticket inventory overselling concurrent reservation"
HISTORY = [
    ("Developer", "We need a ticket reservation flow for the campus festival."),
    ("Agent A", "A plain inventory read followed by a save would be quick to prototype."),
    ("Developer", "The last seat went to two people during the concurrent checkout test."),
    ("Agent A", "The read-then-write prototype is retired. Two requests read the same stock count before either writes."),
    ("Developer", "Use one transactional stock update. A reservation succeeds only when stock is available."),
    ("Agent A", "I drafted the transactional change in reservation.py. Add a test where two requests race for one ticket."),
    ("Developer", "Checkpoint the work. I need to switch coding tools."),
]


def git(repo: Path, *args: str):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, timeout=10)


def mcp_client(db: Path) -> Client:
    return Client(
        StdioTransport(
            command=sys.executable,
            args=["-m", "brain.server"],
            cwd=str(ROOT),
            env={**os.environ, "CORTEX_DB_PATH": str(db), "PYTHONIOENCODING": "utf-8"},
        ),
        timeout=30,
    )


async def call(client: Client, name: str, repo: Path, **params) -> str:
    result = await client.call_tool(name, {"repo_path": str(repo), **params})
    return "\n".join(item.text for item in result.content if item.type == "text")


async def run_demo(budget: int = 720) -> dict:
    with TemporaryDirectory(prefix="cortex-demo-") as directory:
        base = Path(directory)
        repo = base / "campus-tickets"
        repo.mkdir()
        db_path = base / "memory.kuzu"
        git(repo, "init", "-b", "main")
        source = repo / "reservation.py"
        source.write_text("# Initial reservation flow\n", encoding="utf-8")
        git(repo, "add", "reservation.py")
        git(repo, "-c", "user.name=Cortex Demo", "-c", "user.email=demo@example.invalid",
            "commit", "-m", "Initialize ticket reservation demo")
        git(repo, "checkout", "-b", "feature/tickets")
        source.write_text("# Draft transactional stock update\n", encoding="utf-8")

        async with mcp_client(db_path) as first:
            first_tools = {tool.name for tool in await first.list_tools()}
            cold_context = await call(first, "recall", repo, query=QUERY, token_budget=budget)
            subject = {"topic": "ticket inventory", "subject_key": "inventory", "authority": "user"}
            receipts = [
                await call(first, "remember", repo, title="Read then save ticket stock",
                           content="Prototype uses separate read and write operations.", **subject),
                await call(first, "remember", repo, title="Use a transactional stock update",
                           content="Reserve only if stock is available to prevent concurrent overselling.",
                           replaces_previous=True, **subject),
                await call(first, "remember", repo, kind="failed_attempt",
                           title="Separate inventory read and write",
                           content="Two requests saw the same stock count and both reserved the final ticket.",
                           topic="ticket inventory", subject_key="inventory-race"),
                await call(first, "handoff", repo, agent_name="Client A",
                           summary="Drafted the transactional reservation change.",
                           next_steps="Add a test where two requests race for one remaining ticket."),
            ]

        async with mcp_client(db_path) as second:
            second_tools = {tool.name for tool in await second.list_tools()}
            context = await call(second, "recall", repo, query=QUERY, token_budget=budget)
            await call(second, "remember", repo, title="Disposable demo note",
                       content="Temporary record for checking forget.", subject_key="demo-forget")
            forgotten = await call(second, "forget", repo, target="Disposable demo note")
            git(repo, "checkout", "main")
            main_context = await call(second, "recall", repo, query=QUERY, token_budget=budget)

        with project_database(db_path, get_git_context(str(repo)), read_only=True) as db:
            lineage = db.execute(
                "MATCH (new:Memory)-[:SUPERSEDES]->(old:Memory) RETURN new.title, old.title"
            ).get_all()
        history = "\n".join(f"{speaker}: {message}" for speaker, message in HISTORY)
        case = {
            "Current decision": "Use a transactional stock update" in context,
            "Failed approach": "Separate inventory read and write" in context,
            "Next action": "two requests race for one remaining ticket" in context,
            "Modified file": "Saved modified file: reservation.py" in context,
        }
        checks = {
            "Both sessions discovered all required tools": TOOLS <= first_tools and TOOLS <= second_tools,
            "Disposable test memory deleted": forgotten.startswith("Deleted 1 memories"),
            "Retired decision excluded": (
                bool(lineage) and lineage[0][1] == "Read then save ticket stock"
                and lineage[0][1] not in context
            ),
            "Feature memories isolated from main": all(
                snippet not in main_context for snippet in (
                    "transactional stock update", "Separate inventory read and write", "two requests race"
                )
            ),
            "Recall fits its byte budget": len(context.encode("utf-8")) <= budget,
        }
        return {
            "history": HISTORY, "receipts": receipts, "context": context, "cold": cold_context,
            "main": main_context, "lineage": lineage, "query": QUERY, "case": case, "checks": checks,
            "budget": budget, "context_bytes": len(context.encode("utf-8")),
            "history_bytes": len(history.encode("utf-8")),
        }


class DemoHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        self.respond(200, "text/html; charset=utf-8", PAGE.read_bytes())

    def do_POST(self):
        path = urlsplit(self.path).path
        budgets = {"/run/256": 256, "/run/720": 720, "/run/1200": 1200}
        if path not in budgets:
            self.send_error(404)
            return
        port = self.server.server_port
        origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        if self.headers.get("Origin") not in origins:
            self.send_error(403)
            return
        try:
            result = asyncio.run(run_demo(budgets[path]))
            self.respond(200, "application/json", json.dumps(result).encode())
        except Exception as error:
            self.log_error("%s", error)
            self.respond(500, "application/json", b'{"error":"The demo run failed. See terminal output."}')

    def respond(self, status: int, content_type: str, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--check", action="store_true", help="Run the live MCP scenario and print its evidence")
    args = parser.parse_args()
    if args.check:
        result = asyncio.run(run_demo())
        print(json.dumps(result, indent=2))
        if not all([*result["case"].values(), *result["checks"].values()]):
            raise SystemExit(1)
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
        print(f"Open http://127.0.0.1:{server.server_port} for the Cortex demo.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
