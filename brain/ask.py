"""Run one Codex question with local MCP context or handle a Cortex forget command locally."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from brain.cortex_prompt import lookup
from brain.db import DEFAULT_DB_PATH


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    args = parser.parse_args()
    store = Path(os.environ.get("CORTEX_DB_PATH") or DEFAULT_DB_PATH)
    event = {"cwd": str(Path.cwd()), "prompt": args.question}
    metrics = {}
    notes = lookup(event, store, metrics, via_mcp=True)
    if metrics.get("action") == "forget":
        print(notes.split("\n", 1)[-1])
        return
    prompt = f"{notes}\n\nUser question:\n{args.question}"
    result = subprocess.run(["codex", "exec", "--ephemeral", "--sandbox", "read-only", "-"],
                            input=prompt.encode("utf-8"))
    sys.exit(result.returncode)


if __name__ == "__main__":
    main()
