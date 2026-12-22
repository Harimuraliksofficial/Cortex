"""Standalone Windows bootstrap. Requires Python 3.11 and Git."""
import json, os, shutil, subprocess, sys, tempfile, tomllib, time
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def configure(home, roaming, local, codex, exe):
    targets = [home / ".gemini/config/mcp_config.json",
               roaming / "Claude/claude_desktop_config.json"]
    targets.extend((local / "Packages").glob("Claude_*/LocalCache/Roaming/Claude/claude_desktop_config.json"))
    for package in (local / "Packages").glob("Claude_*"):
        targets.append(package / "LocalCache/Roaming/Claude/claude_desktop_config.json")
    config = codex / "config.toml"
    entry = {"command": str(exe), "args": ["serve"]}
    updates = {}
    for path in dict.fromkeys([config, *targets]):
        print("Checking", path)
        raw = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        if path == config:
            servers = tomllib.loads(raw).get("mcp_servers", {})
        else:
            data = json.loads(raw, object_pairs_hook=unique) if raw.strip() else {}
            servers = data.setdefault("mcpServers", {})
        if servers.get("cortex") == entry:
            print("Already configured")
            continue
        if "cortex" in servers or "knowledge-brain" in servers:
            print("SKIPPED existing Cortex connection. Verify in the app.")
            continue
        if path == config:
            new = raw + '\n[mcp_servers.cortex]\ncommand = ' + json.dumps(str(exe), ensure_ascii=False) + '\nargs = ["serve"]\n'
            assert tomllib.loads(new)["mcp_servers"]["cortex"] == entry
        else:
            servers["cortex"] = entry
            new = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        updates[path] = new
    for path, new in updates.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            backup = path.with_name(path.name + ".before-cortex-" + str(time.time_ns()))
            shutil.copy2(path, backup)
            print("Backup:", backup)
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as f:
            f.write(new)
        os.replace(f.name, path)
        print("Added Cortex:", path)


def main():
    if not shutil.which("git"):
        sys.exit("Install Git for Windows, reopen the terminal and retry.")
    home = Path.home()
    root = home / ".cortex"
    env = root / "friend-1.2.2"
    python = env / "Scripts/python.exe"
    cli = env / "Scripts/cortex-cli.exe"
    def run(*args, **kw):
        subprocess.run(args, check=True, **kw)
    if not python.exists():
        run(sys.executable, "-I", "-m", "venv", env)
    run(python, "-I", "-m", "pip", "install", "--index-url", "https://pypi.org/simple",
        "cortex-meow[semantic]==1.2.2")
    try:
        run(python, "-I", "-m", "brain.install_vectors")
    except subprocess.CalledProcessError:
        print("WARNING: model download failed. Keyword search available. Retry setup later.")
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp) / "CortexProbe"
        test.mkdir()
        result = subprocess.check_output([cli, "recall", "installation check"], cwd=test,
            env=dict(os.environ, CORTEX_DB_PATH=str(Path(tmp)/"test.kuzu")))
        if b"| CortexProbe |" not in result:
            sys.exit("MCP recall check failed")
    print("MCP recall passed.")
    configure(home, Path(os.environ["APPDATA"]), Path(os.environ["LOCALAPPDATA"]),
              Path(os.environ.get("CODEX_HOME") or home / ".codex"), cli)
    demo = home / "Cortex-Test"
    demo.mkdir(exist_ok=True)
    print("Restart all three apps. Test with this project:", demo)
    print("For Claude Desktop, include this full path in your prompt.")


if __name__ == "__main__":
    main()
