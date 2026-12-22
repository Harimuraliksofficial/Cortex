import os

import pytest

from brain import Database, MemoryService
from brain import server
from brain.git_context import get_git_context
from brain.projects import home_of, key_for, project_database, recall_projects


def test_project_graph_migration_and_recall(tmp_path, monkeypatch):
    anchor = tmp_path / "legacy.kuzu"
    alpha, bravo, current = [tmp_path / name for name in ("Alpha", "Bravo", "Current")]
    for folder in (alpha, bravo, current):
        folder.mkdir()
    with Database(str(anchor)) as db:
        memory = MemoryService(db)
        old = memory.remember("Rollout", "retired-alpha", repo_path=str(alpha))
        memory.remember("Rollout", "only-alpha", repo_path=str(alpha), replaces_previous=True)
        memory.handoff("Finished rollout", "Watch Alpha rollout", repo_path=str(alpha))
        memory.remember("Rollout", "only-bravo", repo_path=str(bravo))

    monkeypatch.setenv("CORTEX_DB_PATH", str(anchor))
    monkeypatch.setenv("CORTEX_SHARED", "1")
    monkeypatch.setenv("CORTEX_REQUIRE_PATH", "1")
    monkeypatch.delenv("CORTEX_LOCK_WORKSPACE", raising=False)
    for folder in (alpha, bravo):
        assert "only-" + folder.name.lower() in server.recall("Rollout", repo_path=str(folder))
    catalog = server.list_projects()
    for folder in (alpha, bravo):
        key = key_for(get_git_context(str(folder)))
        assert f"@project:{key}" in catalog
        assert f"@project:{key}" in (home_of(anchor) / f"{key}.md").read_text()
    assert "only-alpha" not in server.recall("Rollout", repo_path=str(current))
    context = server.recall("Rollout @project:Alpha @project:Bravo", repo_path=str(current))
    assert "only-alpha" in context and "only-bravo" in context
    context = server.recall("What was the rollout for Bravo?", repo_path=str(current))
    assert "only-bravo" not in context and "only-alpha" not in context
    context = server.recall("Compare Alpha and Bravo rollout", repo_path=str(current))
    assert "only-alpha" not in context and "only-bravo" not in context
    assert "only-alpha" in server.recall("Rollout", projects=["Alpha"])
    assert "only-alpha" in server.recall("Rollout @project:Alpha")
    assert "only-alpha" in server.recall("Rollout", projects=["@project:Alpha"])
    assert "retired-alpha" in server.recall("previous Rollout", projects=["Alpha"])
    assert len(list(home_of(anchor).glob("*.kuzu"))) == 3

    # A successful recall never makes a selected source the write destination.
    server.remember("New fact", "current-only", repo_path=str(current))
    assert "current-only" not in server.recall("New fact", projects=["Alpha", "Bravo"])
    assert "current-only" in server.recall("New fact", repo_path=str(current))
    assert "Deleted 1" in server.forget(old["memory_id"], repo_path=str(alpha), exact_id=True)
    assert "retired-alpha" not in server.recall("previous Rollout", projects=["Alpha"])
    assert "only-bravo" in server.recall("Rollout", projects=["Bravo"])

    bravo_graph = home_of(anchor) / f"{key_for(get_git_context(str(bravo)))}.kuzu"
    os.utime(bravo_graph, (2_000_000_000, 2_000_000_000))
    context = server.recall("Rollout", projects=["Alpha", "Bravo"])
    assert context.index("only-bravo") < context.index("only-alpha")
    for budget in (0, 4, 17, 50, 101):
        assert len(server.recall("Rollout", budget, projects=["Alpha", "Bravo"]).encode()) <= budget


def test_ambiguous_name_and_locked_workspace(tmp_path):
    anchor = tmp_path / "memory.kuzu"
    for parent in ("one", "two"):
        folder = tmp_path / parent / "Same"
        folder.mkdir(parents=True)
        git = get_git_context(str(folder))
        with project_database(anchor, git, read_only=False):
            pass
    with pytest.raises(ValueError, match="ambiguous"):
        recall_projects(anchor, "Recall @project:Same", 1200, None)
    with pytest.raises(ValueError, match="restricted"):
        recall_projects(anchor, "Recall @project:Same", 1200, str(folder), locked=True)


def test_attachment_isolation_and_recent_color(tmp_path, monkeypatch):
    from brain.cortex_prompt import lookup

    anchor = tmp_path / "memory.kuzu"
    monkeypatch.setenv("CORTEX_DB_PATH", str(anchor))
    monkeypatch.setenv("CORTEX_SHARED", "1")
    monkeypatch.delenv("CORTEX_LOCK_WORKSPACE", raising=False)
    refs = []
    for name, color in [("Alpha", "indigo"), ("Bravo", "violet"), ("Current", "orange")]:
        folder = tmp_path / name
        folder.mkdir()
        server.remember("Website color", "retired-crimson", repo_path=str(folder))
        server.remember("Website color", color, repo_path=str(folder))
        refs.append(home_of(anchor) / "Attach" / (key_for(get_git_context(str(folder))) + ".md"))
    assert all(ref.is_file() for ref in refs)
    question = "What is the website colour?"
    event = {"workspacePaths": [str(folder)], "lastUserInput": question}
    current = lookup(event, anchor)
    assert "orange" in current and all(c not in current for c in ("indigo", "violet", "crimson"))
    for reference in (str(refs[0]), refs[0].read_text(), "@" + refs[0].name):
        result = server.recall(question + " " + reference, repo_path=str(folder))
        assert "indigo" in result and "orange" not in result
    event.update(attachments=[{"path": str(refs[0])}, {"uri": refs[1].as_uri()}],
                 lastUserInput=question + " @project:Current")
    single = lookup(dict(event, attachments=[{"content": refs[0].read_text()}]), anchor)
    assert "indigo" in single and "orange" not in single and "violet" not in single
    combined = lookup(event, anchor)
    assert "indigo" in combined and "violet" in combined
    assert "orange" not in combined and "crimson" not in combined
    with pytest.raises(ValueError, match="Unknown"):
        lookup(dict(event, attachments=["Missing--local-123456789abc.md"]), anchor)
    with pytest.raises(ValueError, match="Unknown"):
        server.recall(question + " @project:Missing", repo_path=str(folder))


def test_background_across_client_keys(tmp_path):
    folder = str(tmp_path)
    with Database(str(tmp_path / "theme.kuzu")) as db:
        service = MemoryService(db)
        service.remember("Velora website background color updated to green", "sage #DCE8DD",
                         subject_key="brand-design", repo_path=folder)
        service.handoff("Velora background is sage #DCE8DD", "Preview", repo_path=folder)
        service.remember("Velora background is crimson red", "Website background #DC143C",
                         subject_key="velora.background_color", repo_path=folder)
        for q in ("Velora", "website color", "Velora background", "what is the current background colour?", "compare website colors"):
            result = service.recall(q, repo_path=folder)["context"]
            assert "#DC143C" in result and "#DCE8DD" not in result
        assert "#DCE8DD" in service.recall("previous Velora background", repo_path=folder)["context"]
        service.remember("Velora button background color", "blue", subject_key="button", repo_path=folder)
        assert "blue" in service.recall("button background", repo_path=folder)["context"]
        assert "#DC143C" in service.recall("Velora background", repo_path=folder)["context"]
