"""Stable installed launcher. Activate validated, versioned wheels on next start."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

BASE = "1.2.2"
REPO = "Harimuraliksofficial/Cortex"
ROOT = Path(sys.prefix) / "cortex-releases"


def version(value):
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ValueError("Invalid release version")
    return tuple(map(int, value.split(".")))


def wheel_name(value):
    version(value)
    return f"cortex_graph_memory-{value}-py3-none-any.whl"


def state():
    try:
        data = json.loads((ROOT / "active.json").read_text())
        if version(data["current"]) >= version(BASE):
            return data
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return {"current": BASE, "previous": BASE}


def activate(new, old):
    with tempfile.NamedTemporaryFile(dir=ROOT, mode="w", delete=False) as staged:
        json.dump({"current": new, "previous": old}, staged)
    os.replace(staged.name, ROOT / "active.json")


def stage(value, payload, digest):
    name = wheel_name(value)
    if "sha256:" + hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("Release digest mismatch")
    with tempfile.TemporaryDirectory(dir=ROOT) as temp:
        path = Path(temp) / name
        path.write_bytes(payload)
        smoke = """import sys
sys.path.insert(0,sys.argv[1])
import brain.server, brain.cortex_prompt
assert brain.server.__file__.startswith(sys.argv[1])
from brain import Database,MemoryService
with Database('smoke.kuzu') as db:
    assert MemoryService(db).recall()['context']
"""
        subprocess.run([sys.executable, "-I", "-c", smoke, str(path)], cwd=temp, check=True,
                       capture_output=True, timeout=45)
        target = ROOT / name
        if not target.exists():
            path.replace(target)
        elif target.read_bytes() != payload:
            raise ValueError("Published version changed")
    activate(value, state()["current"])


def check():
    with urlopen(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=10) as response:
        release = json.load(response)
    tag = release["tag_name"]
    if not tag.startswith("cortex-v") or release["draft"] or release["prerelease"]:
        return
    value = tag.removeprefix("cortex-v")
    if version(value) <= version(state()["current"]):
        return
    name = wheel_name(value)
    asset = next(a for a in release["assets"] if a["name"] == name)
    with urlopen(f"https://github.com/{REPO}/releases/download/{tag}/{name}", timeout=30) as response:
        stage(value, response.read(16 * 1024 * 1024), asset["digest"])


def update(action):
    ROOT.mkdir(exist_ok=True)
    lock = ROOT / "updating"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        if time.time() - lock.stat().st_mtime < 600:
            return
        lock.unlink()
        return update(action)
    try:
        if action == "rollback":
            data = state()
            (ROOT / "enabled").unlink(missing_ok=True)
            activate(data["previous"], data["current"])
        else:
            (ROOT / "checked").touch()
            check()
        (ROOT / "status").write_text("OK " + state()["current"])
    except Exception as exc:
        (ROOT / "status").write_text(type(exc).__name__)
        raise
    finally:
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", default="server",
                        choices=["server","hook","ask","enable","disable","check","rollback","status"])
    args, extra = parser.parse_known_args()
    enabled = ROOT / "enabled"
    if args.action in ("enable", "disable"):
        ROOT.mkdir(exist_ok=True)
        if args.action == "enable":
            enabled.touch()
        else:
            enabled.unlink(missing_ok=True)
        return
    if args.action in ("check", "rollback"):
        update(args.action)
        return
    if args.action == "status":
        status = ROOT / "status"
        print(state(), "automatic", enabled.exists(), status.read_text() if status.exists() else "unchecked")
        return
    if args.action == "server" and enabled.exists():
        stamp = ROOT / "checked"
        if not stamp.exists() or time.time() - stamp.stat().st_mtime > 21600:
            subprocess.Popen([sys.executable, "-I", "-m", "cortex_launch", "check"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    value = state()["current"]
    path = ROOT / wheel_name(value)
    if value != BASE and path.is_file():
        sys.path.insert(0, str(path))
    if args.action == "ask":
        from brain.ask import main as ask
        sys.argv[1:] = extra
        ask()
    elif args.action == "hook":
        from brain.cortex_prompt import main as hook
        sys.argv[1:] = extra
        print(json.dumps(hook()))
    else:
        from brain.server import main as serve
        serve()


if __name__ == "__main__":
    main()
