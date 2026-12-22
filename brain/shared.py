"""Read explicitly committed team notes without copying them into private memory."""
import json
from pathlib import Path

from brain.git_context import _git


def shared_rows(git):
    root = Path(git["root_path"])
    name = ".cortex/shared.json"
    if not git["is_git"] or not (root / name).is_file():
        return [], None
    blob = _git(root, "rev-parse", "--verify", "HEAD:" + name)
    if blob.returncode:
        return [], None
    revision = blob.stdout.decode().strip()
    size = _git(root, "cat-file", "-s", revision)
    if size.returncode or int(size.stdout) > 65536:
        raise ValueError("Shared Cortex notes exceed 64 KiB or cannot be read")
    notes = json.loads(_git(root, "cat-file", "blob", revision).stdout)
    if not isinstance(notes, dict):
        raise ValueError("Expected shared notes keyed by subject")
    rows = []
    for key, note in notes.items():
        if not key.strip() or len(key) > 128 or not isinstance(note, str) or not note.strip() or len(note) > 4000:
            raise ValueError("Invalid shared Cortex note")
        rows.append(("shared", key, key, note, "git " + revision[:10], "shared"))
    return rows, revision
