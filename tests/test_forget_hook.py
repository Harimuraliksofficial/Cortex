import subprocess

import pytest

from brain import Database, MemoryService
from brain.cortex_prompt import FORGET_COMMAND, lookup
from brain.git_context import get_git_context
from brain.projects import project_database


@pytest.mark.parametrize("message", [
    'How do I delete the Cortex memory "old"?',
    'Do not forget the Cortex memory "old"',
    '> Forget the Cortex memory "old"',
    'Forget the Cortex memory "old" if it is out of date',
    'Forget the Cortex memory "old"\nHere is an example',
])
def test_only_standalone_deletion_commands_match(message):
    assert not FORGET_COMMAND.fullmatch(message)


def test_forget_hook_calls_real_mcp(tmp_path):
    repo = tmp_path / "target"
    other = tmp_path / "other"
    repo.mkdir()
    other.mkdir()
    subprocess.run(["git", "init", "-qb", "main", str(repo)], check=True)

    def branch(name):
        subprocess.run(["git", "symbolic-ref", "HEAD", "refs/heads/" + name], cwd=repo, check=True)

    store = tmp_path / "memories.kuzu"
    with Database(str(store)) as db:
        service = MemoryService(db)
        branch("other")
        service.remember("Old plan", "branch decoy", repo_path=str(repo))
        branch("main")
        service.remember("Old plan", "sensitive fixture", repo_path=str(repo))
        service.remember("Old planner", "substring decoy", repo_path=str(repo))
        service.remember("Old plan", "project decoy", repo_path=str(other))
        service.remember("Duplicate", "first", repo_path=str(repo))
        id_ = service.remember("Duplicate", "second", repo_path=str(repo))["memory_id"]

    def command(text):
        metrics = {}
        context = lookup({"cwd": str(repo), "prompt": text}, store, metrics)
        assert metrics == {"action": "forget", "transport": "stdio", "status": "ok"}
        assert "sensitive fixture" not in context
        return context

    assert "Deleted 1 memories" in command('Forget the Cortex memory "Old plan"')
    assert "No records deleted" in command('Delete the Cortex memory “Duplicate”')
    assert "Deleted 1 memories" in command(f"Forget the Cortex record {id_}")
    assert "Deleted 0 memories" in command('Forget the Cortex memory "Old plan"')
    git = get_git_context(str(repo), include_dirty=False)
    with project_database(store, git, read_only=True) as db:
        assert {r[0] for r in db.execute("MATCH (m:Memory) RETURN m.content").get_all()} == {
            "branch decoy", "substring decoy", "first",
        }
