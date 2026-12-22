"""Project graph routing, lazy legacy migration, and scoped recall."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from brain.db import Database
from brain.git_context import get_git_context


def home_of(anchor):
    return Path(anchor).resolve().with_suffix(".projects")


def key_for(git):
    name = re.sub(r"[^a-zA-Z0-9_-]+", "-", git["repo_name"]).strip("-_")[:48]
    return f"{name or 'project'}--{git['repo_id']}"


def _publish(staged, target):
    try:
        os.link(staged, target)
    except FileExistsError:
        pass


def _copy_project(anchor, dest, repo_id):
    # Copy one project from a consistent legacy snapshot, preserving record IDs and dates.
    if not Path(anchor).is_file():
        return
    legacy = Database(str(anchor), read_only=True)
    with legacy, legacy.transaction(read_only=True), dest.transaction():
        for label in ("Memory", "Handover"):
            columns = [name for name, in legacy.execute(
                f"CALL table_info('{label}') RETURN name").get_all()]
            fields = ", ".join(f"n.{name}" for name in columns)
            records = legacy.execute(
                f"MATCH (n:{label}) WHERE n.repo_id=$repo RETURN {fields}",
                {"repo": repo_id}).get_all()
            timestamps = {"created_at", "updated_at", "expires_at"}
            assignments = ", ".join(
                f"{name}:CAST(nullif(row.{name}, '') AS TIMESTAMP)" if name in timestamps
                else f"{name}:row.{name}" for name in columns)
            for offset in range(0, len(records), 128):
                batch = [
                    {name: (str(value) if value is not None else "") if name in timestamps else value
                     for name, value in zip(columns, row)}
                    for row in records[offset:offset + 128]
                ]
                dest.execute(f"UNWIND $rows AS row CREATE (:{label} {{{assignments}}})", {"rows": batch})
        edges = legacy.execute("""
            MATCH (a:Memory)-[r:SUPERSEDES]->(b:Memory)
            WHERE a.repo_id=$repo AND b.repo_id=$repo
            RETURN a.id,b.id,r.reason,r.created_at
        """, {"repo": repo_id}).get_all()
        for offset in range(0, len(edges), 128):
            batch = [dict(zip(("source", "target", "reason", "created"), row))
                     for row in edges[offset:offset + 128]]
            dest.execute("""
                UNWIND $rows AS row MATCH (a:Memory {id:row.source}), (b:Memory {id:row.target})
                CREATE (a)-[:SUPERSEDES {reason:row.reason, created_at:row.created}]->(b)
            """, {"rows": batch})


@contextmanager
def project_database(anchor, git, *, read_only):
    folder = home_of(anchor)
    key = key_for(git)
    graph = folder / f"{key}.kuzu"
    manifest = folder / f"{key}.json"
    reference = folder / f"{key}.md"
    picker = folder / "Attach"
    picker.mkdir(parents=True, exist_ok=True)
    shortcut = picker / reference.name
    if manifest.is_file() and not graph.is_file():
        raise RuntimeError("Registered project graph is missing. Restore it before continuing.")
    if not all(p.is_file() for p in (graph, manifest, reference, shortcut)):
        with TemporaryDirectory(dir=folder) as temp:
            staging = Path(temp)
            if not graph.is_file():
                pending = staging / "project.kuzu"
                with Database(str(pending)) as dest:
                    _copy_project(anchor, dest, git["repo_id"])
                _publish(pending, graph)
            info = staging / "project.json"
            info.write_text(json.dumps({"root": git["root_path"]}), encoding="utf-8")
            _publish(info, manifest)
            note = staging / "project.md"
            note.write_text(f"# Cortex project reference\n\n@project:{key}\n", encoding="utf-8")
            _publish(note, reference)
            _publish(note, shortcut)
    with Database(str(graph), read_only=read_only) as db:
        yield db


def project_catalog(anchor):
    projects = []
    for manifest in home_of(anchor).glob("*.json"):
        try:
            root = Path(json.loads(manifest.read_text(encoding="utf-8"))["root"])
            graph = manifest.with_suffix(".kuzu")
            if root.is_absolute() and root.is_dir():
                projects.append((manifest.stem, root, graph.stat().st_mtime))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(projects, key=lambda item: (-item[2], item[0].casefold()))


TAG = re.compile(r'(?<![\w@])@(?:(?:project:)(?:"([^"\r\n]+)"|([\w-]+))|([\w-]+)\.kuzu\b)',
                 re.IGNORECASE)
MAX_PROJECTS = 5


REFERENCE = re.compile(r"(?<![\w-])([\w-]+--(?:local-[0-9a-f]{12}|[0-9a-f]{16}))\.(?:md|kuzu)\b", re.I)


def attached_projects(event):
    keys = []
    for field in ("attachments", "files", "attachedFiles"):
        items = event.get(field) or []
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                content = item.get("content") or item.get("text")
                if isinstance(content, str) and content.strip().startswith("# Cortex project reference"):
                    tags = project_tags(content)
                    if not tags:
                        raise ValueError("Invalid Cortex reference.")
                    keys.extend(tags)
                    continue
                item = next((item[k] for k in ("path", "uri", "filePath", "name", "filename")
                             if isinstance(item.get(k), str) and REFERENCE.search(item[k])), "")
            if isinstance(item, str):
                keys.extend(REFERENCE.findall(item))
    return list(dict.fromkeys(keys))


def project_tags(query):
    files = REFERENCE.findall(query)
    if files:
        return files
    matches = list(TAG.finditer(query))
    if query.lower().count("@project:") > sum(m[3] is None for m in matches):
        raise ValueError("Invalid project tag. Use a complete tag from list_projects.")
    return [next(group for group in m.groups() if group) for m in matches]


def select_projects(query, folder, catalog, explicit=()):
    aliases = explicit or project_tags(query)
    candidates = {tag: path for tag, path, _ in catalog}
    paths = set()
    for alias in aliases:
        tag = TAG.fullmatch(alias.strip())
        if tag:
            alias = next(group for group in tag.groups() if group)
        elif match := REFERENCE.search(alias):
            alias = match.group(1)
        lookup = re.sub(r"\.(?:md|kuzu)$", "", alias, flags=re.IGNORECASE).casefold()
        matches = [path for key, path in candidates.items() if key.casefold() == lookup]
        if not matches:
            matches = list({path for path in candidates.values() if path.name.casefold() == lookup})
        if len(matches) != 1:
            raise ValueError(f"Unknown or ambiguous project {alias!r}. Choose a tag from list_projects.")
        root = matches[0]
        actual = key_for(get_git_context(str(root), include_dirty=False, scope_only=True))
        if candidates.get(actual) != root or (lookup in {k.casefold() for k in candidates}
                                               and actual.casefold() != lookup):
            raise ValueError("Stale project reference. Reopen the project to register it.")
        paths.add(root)
    if len(paths) > MAX_PROJECTS:
        raise ValueError(f"Select up to {MAX_PROJECTS} projects per recall.")
    if not paths:
        return [Path(folder)] if folder else []
    # Catalog order prefers graphs updated most recently.
    return list(dict.fromkeys([p for _, p, _ in catalog if p in paths] + sorted(paths)))


def recall_projects(anchor, query, budget, folder, explicit=(), *, locked=False):
    from brain.memory_service import MAX_BUDGET, MemoryService

    if not 0 <= budget <= MAX_BUDGET or len(query) > 4096:
        raise ValueError("Invalid recall budget or query length.")
    selected = explicit or project_tags(query)
    if locked and selected:
        raise ValueError("This server is restricted to the open project.")
    if selected:
        paths = select_projects(query, folder, project_catalog(anchor), selected)
    else:
        paths = [Path(folder)] if folder else []
    if not paths:
        raise ValueError("Open a project or select a tag from list_projects.")
    terms = REFERENCE.sub(" ", TAG.sub(" ", query)).strip()
    contexts = []
    for i, path in enumerate(paths):
        git = get_git_context(str(path), include_dirty=False, scope_only=True)
        if selected:
            graph = home_of(anchor) / (key_for(git) + ".kuzu")
            if not graph.is_file():
                raise ValueError("Stale project reference. Reopen that project to register it.")
        # Split the cap while giving any extra bytes to the newest graphs.
        share, extra = divmod(max(0, budget - (len(paths) - 1) * 2), len(paths))
        with project_database(anchor, git, read_only=True) as db:
            result = MemoryService(db).recall(terms, share + (i < extra), str(path), graph_only=bool(selected))
        contexts.append(result)
    if len(contexts) == 1:
        return contexts[0]
    combined = "\n\n".join(r["context"] for r in contexts if r["context"])
    return {"context": combined, "metrics": {"projects": len(paths), "context_bytes": len(combined.encode())}}
