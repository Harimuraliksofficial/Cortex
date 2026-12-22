import json
import subprocess
import sys
from pathlib import Path

from brain import Database, MemoryService
from brain.retrieval import rank


def test_oversize_matching_sentence_and_budget(tmp_path):
    with Database(str(tmp_path / "db.kuzu")) as db:
        service = MemoryService(db)
        service.remember("Runbook", "測" * 500 + ".\nQuota is 15 requests daily.\n" + "測" * 500,
                         repo_path=str(tmp_path))
        result = service.recall("quota", 160, str(tmp_path))
        assert "[excerpt] Quota is 15 requests daily." in result["context"]
        assert len(result["context"].encode()) <= 160
        assert result["metrics"]["excerpts"] == 1


def test_long_query_preserves_last_identifier(monkeypatch):
    monkeypatch.setenv("CORTEX_SEMANTIC", "0")
    rows = [("decision", "policy", "TokenExpiry", "after 60s", "user", "auth")]
    result, _ = rank(" ".join(f"noise{i}" for i in range(100)) + " token_expiry", rows)
    assert result[0][3] == "TokenExpiry"


def test_real_stdio_hook(tmp_path, monkeypatch):
    path = tmp_path / "db.kuzu"
    with Database(str(path)) as db:
        MemoryService(db).remember("Marker", "verified", repo_path=str(tmp_path))
    monkeypatch.setenv("CORTEX_HOOK_BYTES", "200")
    script = Path(__file__).resolve().parents[1] / "scripts" / "cortex_prompt.py"
    event = dict(hook_event_name="UserPromptSubmit", cwd=str(tmp_path), prompt="Marker")
    response = subprocess.check_output([sys.executable, "-I", str(script), str(path), "probe", "--mcp"],
                                       input=json.dumps(event).encode(), timeout=45)
    assert "verified" in json.loads(response)["hookSpecificOutput"]["additionalContext"]
    stats = json.loads((tmp_path / "hook-status.jsonl").read_text())
    assert stats["transport"] == "stdio" and stats["context_bytes"] <= 200
