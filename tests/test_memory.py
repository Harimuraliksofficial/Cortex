import subprocess

import pytest


def test_locked_demo_workspace(tmp_path, monkeypatch):
    from brain import server
    root = tmp_path / "demo"
    root.mkdir()
    monkeypatch.setenv("CORTEX_REPO_PATH", str(root))
    monkeypatch.setenv("CORTEX_LOCK_WORKSPACE", "1")
    assert server.workspace("") == server.workspace(str(root / "nested")) == str(root.resolve())
    with pytest.raises(ValueError):
        server.workspace(str(tmp_path))
    with pytest.raises(ValueError):
        server.forget("sample", all_workspaces=True)
    monkeypatch.delenv("CORTEX_LOCK_WORKSPACE")
    assert server.workspace(str(tmp_path)) == str(tmp_path)

from brain.db import Database
from brain.git_context import get_git_context
from brain.memory_service import MemoryService


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repository(tmp_path):
    repo = tmp_path / "working tree"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    (repo / "tracked.txt").write_text("start", encoding="utf-8")
    git(repo, "add", "tracked.txt")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "initial")
    return repo


@pytest.fixture
def brain(tmp_path):
    with Database(str(tmp_path / "test.kuzu")) as db:
        yield MemoryService(db)


def test_branch_isolation_on_both_reads_and_replacements(brain, repository):
    path = str(repository)
    brain.remember("Use SQLite", "local file", subject_key="store", repo_path=path)
    brain.handoff("Main checkpoint", "Write storage tests", repo_path=path)
    git(repository, "checkout", "-b", "feature")
    update = brain.remember(
        "Use PostgreSQL", "remote store", subject_key="store", replaces_previous=True, repo_path=path
    )
    brain.handoff("Feature checkpoint", "Write feature tests", repo_path=path)
    assert update["superseded_id"] is None
    result = brain.recall(repo_path=path)["context"]
    assert "PostgreSQL" in result and "SQLite" not in result and "Main checkpoint" not in result
    git(repository, "checkout", "main")
    result = brain.recall(repo_path=path)["context"]
    assert "SQLite" in result and "PostgreSQL" not in result and "Feature checkpoint" not in result


def test_scope_for_forget_includes_only_target_project(brain, repository, tmp_path):
    other = tmp_path / "second-project"
    other.mkdir()
    for repo in (str(repository), str(other)):
        brain.remember("Decision", "keep", topic="target-term", repo_path=repo)
        brain.handoff("Previous", "original", blockers="TARGET-TERM", repo_path=repo)
        brain.handoff("Later", "follow up", agent_name="target-term", repo_path=repo)
    result = brain.forget("TARGET-TERM", repo_path=str(repository))
    assert result == {"status": "success", "scrubbed_memories": 1, "scrubbed_handovers": 2}
    assert "Decision" not in brain.recall(repo_path=str(repository))["context"]
    assert "Decision" in brain.recall(repo_path=str(other))["context"]
    with pytest.raises(ValueError, match="target"):
        brain.forget(" ", repo_path=str(repository))


def test_supersession_targets_kind_and_proposed_cannot_retire_active(brain, repository):
    scope = {"subject_key": "storage", "repo_path": str(repository)}
    first = brain.remember("Original", "current rule", **scope)
    brain.remember("Retain offline access", "required", kind="constraint", **scope)
    proposed = brain.remember(
        "Untrusted title", "proposal", replaces_previous=True, origin_trust="external_untrusted", **scope
    )
    assert proposed["recorded_status"] == "proposed" and proposed["superseded_id"] is None
    conflict = brain.remember("Agent title", "proposal", replaces_previous=True, authority="agent", **scope)
    assert conflict["conflict_detected"]
    pending = brain.recall(repo_path=str(repository))["context"]
    assert "Original" in pending and "conflicts pending review: 1" in pending
    assert "Untrusted title" not in pending and "Agent title" not in pending
    new = brain.remember("Replacement", "revised rule", replaces_previous=True, **scope)
    assert new["superseded_ids"] == [first["memory_id"]]
    result = brain.recall(repo_path=str(repository))["context"]
    assert "Replacement" in result and "Original" not in result and "Retain offline access" in result
    assert brain.db.execute("MATCH ()-[r:SUPERSEDES]->() RETURN count(r)").get_next() == [1]


@pytest.mark.parametrize("budget", [0, 1, 64, 140, 256, 1200])
def test_full_unicode_context_fits_budget(brain, repository, budget):
    path = str(repository)
    (repository / "résumé with spaces.txt").touch()
    brain.handoff("परियोजना" * 100, "Run the tests.", "⚠" * 100, repo_path=path)
    brain.remember("Storage storage oversized", "測" * 1000, topic="storage", repo_path=path)
    brain.remember("Small", "storage proof", topic="general", repo_path=path)
    result = brain.recall("storage!", budget, path)
    assert len(result["context"].encode("utf-8")) == result["metrics"]["context_bytes"] <= budget
    assert "oversized" not in result["context"]
    if budget >= 140:
        assert "Run the tests." in result["context"] and "storage proof" in result["context"]


def test_query_filters_substrings_and_keeps_constraints(brain, repository):
    path = str(repository)
    brain.remember("Car parts", "replace the wheel", repo_path=path)
    brain.remember("Search index", "rebuild daily", repo_path=path)
    brain.remember("Retain backups", "keep seven days", kind="constraint", repo_path=path)
    context = brain.recall("CAR?", repo_path=path)["context"]
    assert "Car parts" in context and "Search index" not in context and "Retain backups" in context
    with pytest.raises(ValueError, match="token_budget"):
        brain.recall(token_budget=-1, repo_path=path)


@pytest.mark.parametrize("operation, query_marker", [
    ("handoff", "CREATE (:Handover"),
    ("remember", "CREATE (new)-"),
])
def test_failed_multi_step_write_rolls_back(brain, repository, monkeypatch, operation, query_marker):
    path = str(repository)
    brain.handoff("Original checkpoint", "original next step", repo_path=path)
    brain.remember("Original decision", "before", topic="store", repo_path=path)
    execute = brain.db.execute

    def fail_once(query, parameters=None):
        if query_marker in query:
            raise RuntimeError("simulated failure")
        return execute(query, parameters)

    with monkeypatch.context() as patch:
        patch.setattr(brain.db, "execute", fail_once)
        with pytest.raises(RuntimeError, match="simulated failure"):
            if operation == "handoff":
                brain.handoff("New checkpoint", "new next step", repo_path=path)
            else:
                brain.remember("New decision", "after", topic="store", replaces_previous=True, repo_path=path)
    context = brain.recall(repo_path=path)["context"]
    assert "Original checkpoint" in context and "original next step" in context
    assert "Original decision" in context and "New decision" not in context


def test_git_context_handles_unborn_head_rename_and_detached(repository, tmp_path):
    git(repository, "mv", "tracked.txt", "résumé with spaces.txt")
    info = get_git_context(str(repository))
    assert info["branch"] == "main"
    assert info["dirty_files"] == ["résumé with spaces.txt"]
    git(repository, "checkout", "--detach")
    assert get_git_context(str(repository))["branch"] == f"detached:{info['head_commit']}"
    newborn = tmp_path / "unborn"
    newborn.mkdir()
    git(newborn, "init", "-b", "fresh")
    info = get_git_context(str(newborn))
    assert info["is_git"] and info["branch"] == "fresh" and info["head_commit"] is None
    with pytest.raises(FileNotFoundError):
        get_git_context(str(tmp_path / "missing"))


def test_existing_graph_reopens_read_only(tmp_path, repository):
    db_path = str(tmp_path / "brain.kuzu")
    with Database(db_path) as db:
        MemoryService(db).remember("Persisted decision", "text", repo_path=str(repository))
    with Database(db_path, read_only=True) as db:
        assert db.read_only
        assert "Persisted decision" in MemoryService(db).recall(repo_path=str(repository))["context"]

def test_shared_project_switch(tmp_path, monkeypatch):
    from brain import server
    from scripts.cortex_prompt import lookup
    first, second = tmp_path / "one", tmp_path / "two"
    first.mkdir()
    second.mkdir()
    store = tmp_path / "shared.kuzu"
    with Database(str(store)):
        pass
    monkeypatch.setenv("CORTEX_SHARED", "1")
    monkeypatch.setenv("CORTEX_DB_PATH", str(store))
    monkeypatch.setenv("CORTEX_REPO_PATH", str(first))
    monkeypatch.delenv("CORTEX_LOCK_WORKSPACE", raising=False)
    monkeypatch.setenv("CORTEX_REQUIRE_PATH", "1")
    with pytest.raises(ValueError):
        server.workspace("")
    server.remember("Marker", "bluebird", repo_path=str(second))
    monkeypatch.delenv("CORTEX_REQUIRE_PATH")
    assert "bluebird" in server.recall()
    assert "bluebird" not in server.recall(repo_path=str(first))
    assert "bluebird" in lookup({"cwd":str(second), "prompt":"Marker"}, store)
    server.handoff("work", "check results", repo_path=str(first))
    assert "check results" in server.recall()
    assert "bluebird" not in server.recall()
    with pytest.raises(ValueError):
        server.forget("Marker")
