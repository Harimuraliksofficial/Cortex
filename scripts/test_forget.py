"""Verify explicit database-wide removal without opening a user's Cortex store."""

from brain.db import Database
from brain.memory_service import MemoryService


def test_database_wide_forget(tmp_path):
    with Database(str(tmp_path / "memory.kuzu")) as db:
        service = MemoryService(db)
        target = "disposable benchmark note"
        for name in ("first", "second"):
            workspace = tmp_path / name
            workspace.mkdir()
            service.remember("Sample", target, repo_path=str(workspace))
            service.handoff(target, "Continue", repo_path=str(workspace))
        result = service.forget(target, all_workspaces=True)
        assert result["scrubbed_memories"] == result["scrubbed_handovers"] == 2
        for label in ("Memory", "Handover"):
            assert db.execute(f"MATCH (n:{label}) RETURN count(n)").get_next() == [0]
