from datetime import datetime

import pytest

from brain import Database, MemoryService
from brain.db import LEAN_DDL


def test_expiry_is_enforced_on_read_and_cleanup_is_scoped(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    path = str(tmp_path / "mem.kuzu")
    with Database(path) as db:
        service = MemoryService(db)
        service.remember("Durable constraint", "Preserved", kind="constraint", repo_path=str(first))
        ids = [service.remember("Scratch result", "sentinel", kind="temporary",
                                ttl_hours=12, repo_path=str(repo))["memory_id"]
               for repo in (first, second)]
        assert "sentinel" in service.recall(repo_path=str(first))["context"]
        # Earlier clients only select active records.
        assert not db.execute("MATCH (m:Memory) WHERE m.id IN $ids AND m.status='active' RETURN m.id",
                              {"ids": ids}).get_all()
        db.execute("MATCH (m:Memory) WHERE m.id IN $ids SET m.expires_at = $past",
                   {"ids": ids, "past": datetime(2000, 1, 1)})
    with Database(path, read_only=True) as db:
        service = MemoryService(db)
        assert "sentinel" not in service.recall("scratch", repo_path=str(first))["context"]
        assert service.purge_expired(str(first)) == 1
    with Database(path) as db:
        service = MemoryService(db)
        assert service.purge_expired(str(first), dry_run=False) == 1
        assert service.purge_expired(str(second)) == 1
        service.handoff("Checkpoint", "Resume", repo_path=str(second))
        assert not db.execute("MATCH (m:Memory) WHERE m.id IN $ids RETURN m.id", {"ids": ids}).get_all()
        assert "Preserved" in service.recall(repo_path=str(first))["context"]


def test_forget_exact_id_preview_and_deletion(tmp_path):
    with Database(str(tmp_path / "mem.kuzu")) as db:
        service = MemoryService(db)
        repo = str(tmp_path)
        old = service.remember("Plan", "Old", repo_path=repo)["memory_id"]
        service.remember("Plan", "New", repo_path=repo, replaces_previous=True)
        assert service.forget("Plan", repo, dry_run=True)["scrubbed_memories"] == 2
        assert "Old" in service.recall("previous plan", repo_path=repo)["context"]
        assert service.forget(old, repo, exact_id=True)["scrubbed_memories"] == 1
        recalled = service.recall("previous plan", repo_path=repo)["context"]
        assert "New" in recalled and "Old" not in recalled
        assert service.forget(old, repo, exact_id=True)["scrubbed_memories"] == 0


def test_legacy_database_and_lifetime_validation(tmp_path):
    import kuzu

    path = str(tmp_path / "legacy.kuzu")
    with kuzu.Database(path) as raw:
        conn = kuzu.Connection(raw)
        try:
            for statement in LEAN_DDL:
                conn.execute(statement).close()
        finally:
            conn.close()
    with Database(path, read_only=True) as db:
        assert not db.has_expiry
        assert MemoryService(db).recall(repo_path=str(tmp_path))["context"]
    with Database(path) as db:
        service = MemoryService(db)
        assert db.has_expiry
        with pytest.raises(ValueError, match="temporary notes"):
            service.remember("Rule", "No expiry", kind="constraint", ttl_hours=1)
        with pytest.raises(ValueError, match="require ttl_hours"):
            service.remember("Scratch", "No expiry", kind="temporary")
