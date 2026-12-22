import hashlib
import subprocess
import zipfile
from pathlib import Path

import pytest

import cortex_launch as launcher
from brain import Database, MemoryService


def test_shared_and_retired(tmp_path):
    repo = tmp_path / "fixture"
    repo.mkdir()

    def git(*args):
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                        *args], check=True, cwd=repo, capture_output=True)

    git("init", "-b", "main")
    note = repo / ".cortex/shared.json"
    note.parent.mkdir()
    note.write_text('{"Color": "violet"}')
    git("add", ".")
    git("commit", "-m", "team")
    with Database(str(tmp_path/"fixture.kuzu")) as db:
        service = MemoryService(db)
        def recall(q):
            return service.recall(q, repo_path=str(repo))["context"]
        note.write_text('{"Color": "lime"}')
        assert "violet" in recall("color")
        assert "violet" not in service.recall("color", repo_path=str(repo), graph_only=True)["context"]
        git("commit", "-am", "update")
        assert "lime" in recall("color") and "violet" not in recall("color")
        for value in ["first", "second"]:
            service.remember("region", value, replaces_previous=True, repo_path=str(repo))
        assert "first" not in recall("region")
        assert "[RETIRED] region: first" in recall("previous region")
        note.write_text("{")
        git("commit", "-am", "invalid")
        assert "second" in recall("region") and "Unable to read" in recall("region")


def test_release_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    wheel = tmp_path / "test.zip"
    with zipfile.ZipFile(wheel, "w") as archive:
        for source in Path("brain").glob("*.py"):
            archive.write(source)
    payload = wheel.read_bytes()
    with pytest.raises(ValueError):
        launcher.stage("9.0.0", payload, "wrong")
    assert launcher.state()["current"] == launcher.BASE
    launcher.stage("9.0.0", payload, "sha256:" + hashlib.sha256(payload).hexdigest())
    assert launcher.state()["current"] == "9.0.0"
    launcher.update("rollback")
    assert launcher.state()["current"] == launcher.BASE
