"""Evaluate 30 labeled recall queries against a synthetic on-disk project."""

import statistics
from pathlib import Path
from tempfile import TemporaryDirectory

from brain.db import Database
from brain.memory_service import MemoryService

TOPICS = [
    "authentication", "queues", "inventory", "webhooks", "backups", "billing",
    "telemetry", "search", "reports", "deployment", "caching", "routing",
    "permissions", "notifications", "migrations",
]
BUDGET = 160


def main():
    cases = [
        (area, stage, f"{area} {stage} policy")
        for area in TOPICS for stage in ("preview", "release")
    ]
    with TemporaryDirectory(prefix="cortex-evaluation-") as directory:
        root = Path(directory)
        repo = root / "project"
        repo.mkdir()
        db_path = root / "evaluation.kuzu"
        with Database(str(db_path)) as db:
            brain = MemoryService(db)
            for area, stage, title in cases:
                brain.remember(title, f"{area.capitalize()} policy for the {stage} stage.",
                               subject_key=f"{area}-{stage}", repo_path=str(repo))
        with Database(str(db_path), read_only=True) as db:
            brain = MemoryService(db)
            hits = 0
            wrong = 0
            latencies = []
            for area, stage, expected in cases:
                result = brain.recall(f"{area} {stage}?", token_budget=BUDGET, repo_path=str(repo))
                context, metrics = result["context"], result["metrics"]
                assert metrics["context_bytes"] == len(context.encode("utf-8")) <= BUDGET
                hits += expected in context
                wrong += sum(title in context for _, _, title in cases if title != expected)
                latencies.append(metrics["latency_ms"])
    p95 = statistics.quantiles(latencies, n=20, method="inclusive")[18]
    print(f"Required memory found: {hits}/{len(cases)}")
    print(f"Other labeled memories included: {wrong}")
    print(f"Responses within {BUDGET} UTF-8 bytes: {len(cases)}/{len(cases)}")
    print(f"Recall service time including Git, on this machine: p50 {statistics.median(latencies):.1f} ms, p95 {p95:.1f} ms")
    if hits != len(cases) or wrong:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
