import json
import subprocess
import sys
from pathlib import Path

import pytest

from brain import Database, MemoryService
from brain.cortex_prompt import lookup
from brain import retrieval


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "fixture.kuzu"
    with Database(str(path)) as db:
        service = MemoryService(db)
        for _ in range(2):
            service.remember("apiRateLimit", "50 rpm", repo_path=str(tmp_path))
        service.remember("Authentication", "Passkeys", repo_path=str(tmp_path))
        service.handoff("Unrelated slides", "Publish slides", repo_path=str(tmp_path))
    return path


def test_hook_ranking_and_miss(store, monkeypatch):
    monkeypatch.setenv("CORTEX_SEMANTIC", "0")
    event = {"workspacePaths": [str(store.parent)], "lastUserInput": "API_rate_limit"}
    context = lookup(event, store)
    assert context.count("50 rpm") == 1 and "slides" not in context
    assert "Passkeys" in lookup(dict(event, lastUserInput="sign in"), store)
    for prompt in ["!!!", "what was the", "zx41872"]:
        omitted = lookup(dict(event, lastUserInput=prompt), store)
        assert "Passkeys" not in omitted and "slides" not in omitted and "rpm" not in omitted
    assert "slides" in lookup(dict(event, lastUserInput="resume"), store)
    assert "No unique" in lookup(dict(event, workspacePaths=["a", "b"]), store)


def test_missing_encoder_degrades_to_concepts(store, monkeypatch):
    monkeypatch.setattr(retrieval, "MODEL", store.parent)
    monkeypatch.setenv("CORTEX_SEMANTIC", "1")
    metrics = {}
    assert "Passkeys" in lookup(dict(cwd=str(store.parent), prompt="login"), store, metrics)
    assert metrics["retrieval"] == "lexical-fallback"


@pytest.mark.parametrize("antigravity", [True, False])
def test_process_output_and_log_privacy(store, antigravity):
    prompt = "api_rate_limit privateFixtureX"
    event = dict(hookEventName="PreInvocation", lastUserInput=prompt) if antigravity else dict(
        hook_event_name="UserPromptSubmit", prompt=prompt)
    script = Path(__file__).resolve().parents[1] / "scripts" / "cortex_prompt.py"
    command = [sys.executable, "-I", str(script), str(store)]
    payload = json.dumps(dict(event, cwd=str(store.parent))).encode()
    result = json.loads(subprocess.check_output(command, input=payload))
    body = (result["injectSteps"][0]["systemMessage"]["systemMessage"] if antigravity
            else result["hookSpecificOutput"]["additionalContext"])
    assert "50 rpm" in body
    log = (store.parent / "hook-status.jsonl").read_text()
    assert "privateFixtureX" not in log and "rpm" not in log and "apiRateLimit" not in log
    assert json.loads(log)["status"] == "ok"
    command[-1] = str(store.parent / "absent.kuzu")
    assert b"lookup failed" in subprocess.check_output(command, input=payload)
    assert not Path(command[-1]).exists()

def test_complete_excerpt_with_unicode_budget(tmp_path):
    with Database(str(tmp_path / "test.kuzu")) as db:
        service = MemoryService(db)
        service.remember("Notes", "Large. " * 350 + "Keep Pinecone offline. " + "More. " * 350,
                         repo_path=str(tmp_path))
        context = service.recall("Pinecone", 180, str(tmp_path))["context"]
        assert "[excerpt] Keep Pinecone offline." in context
        assert len(context.encode()) <= 180
