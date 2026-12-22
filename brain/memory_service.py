from brain.retrieval import rank, terms
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

from brain.db import Database, get_db
from brain.git_context import get_git_context
from brain.shared import shared_rows

MAX_BUDGET = 32768
LIVE = "(m.expires_at IS NULL OR m.expires_at > current_timestamp())"


def _background_subject(title):
    words = terms(title)
    if "background" not in words:
        return None
    before, after = words[:words.index("background")], words[words.index("background") + 1:]
    if "image" in after or "gradient" in after or "animation" in after:
        return None
    if after and after[0] not in {"color", "colour", "updated", "set", "changed"} and not re.search(
        r"\bbackground\s+(?:is|to|#)", title, re.I
    ):
        return None
    return tuple(w for w in before if w not in {"website", "site", "webpage", "updated", "changed"})


def _required(value: str, label: str, limit: int) -> str:
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"{label} must contain 1 to {limit} characters")
    return value


def _display(value: str) -> str:
    return " ".join(value.split())


def _units(text: str) -> int:
    return len(text.encode("utf-8", errors="replace"))


class MemoryService:
    def __init__(self, db: Database | None = None):
        self.db = db if db is not None else get_db()

    def _expired(self, repo, *, delete):
        if not self.db.has_expiry:
            return 0
        query = "MATCH (m:Memory) WHERE m.repo_id = $repo AND m.expires_at <= $cutoff"
        params = {"repo": repo, "cutoff": datetime.now(timezone.utc).replace(tzinfo=None)}
        count = self.db.execute(query + " RETURN count(m)", params).get_next()[0]
        if count and delete:
            self.db.execute(query + " DETACH DELETE m", params)
        return count

    def purge_expired(self, repo_path: str | None = None, *, dry_run: bool = True) -> int:
        """Count or delete entries whose explicitly assigned lifetime has elapsed."""
        repo = get_git_context(repo_path, scope_only=True)["repo_id"]
        with self.db.transaction(read_only=dry_run):
            return self._expired(repo, delete=not dry_run)

    def remember(
        self, title: str, content: str, topic: str = "general", kind: str = "decision",
        subject_key: str = "", authority: str = "user", origin_trust: str = "direct_user",
        replaces_previous: bool = False, repo_path: str | None = None,
        agent_name: str = "agent", *, ttl_hours: int | None = None,
    ) -> dict:
        title = _required(title, "title", 256)
        content = _required(content, "content", 16000)
        topic = _required(topic, "topic", 128).lower()
        key = _required(subject_key.strip() or topic, "subject_key", 256).lower()
        if kind not in {"decision", "constraint", "failed_attempt", "preference", "temporary"}:
            raise ValueError("Unknown memory kind")
        expires = None
        if kind == "temporary":
            if type(ttl_hours) is not int or not 1 <= ttl_hours <= 720:
                raise ValueError("Temporary notes require ttl_hours from 1 through 720")
            if replaces_previous:
                raise ValueError("Temporary notes cannot replace other memories")
            expires = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=ttl_hours)
        elif ttl_hours is not None:
            raise ValueError("ttl_hours applies only to temporary notes")
        if authority not in {"user", "agent"}:
            raise ValueError("authority must be user or agent")
        if origin_trust not in {"direct_user", "external_untrusted"}:
            raise ValueError("origin_trust must be direct_user or external_untrusted")
        git = get_git_context(repo_path, include_dirty=False)
        scope = {"repo": git["repo_id"], "branch": git["branch"]}
        memory_id = str(uuid.uuid4())
        with self.db.transaction():
            self._expired(scope["repo"], delete=True)
            existing = self.db.execute(
                """
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch AND m.subject_key = $key
                  AND m.kind = $kind AND m.status IN ['active', 'temporary']
                RETURN m.id, m.authority, m.title ORDER BY m.created_at DESC, m.id
                """,
                {**scope, "key": key, "kind": kind},
            ).get_all()
            user_choice = next((row for row in existing if row[1] == "user"), None)
            conflict = authority == "agent" and user_choice is not None
            status = "temporary" if expires is not None else "active"
            if conflict or origin_trust == "external_untrusted":
                status = "proposed"
            replaced = [row[0] for row in existing] if replaces_previous and status == "active" else []
            self.db.execute(
                """
                CREATE (:Memory {
                    id: $id, repo_id: $repo, branch: $branch, kind: $kind, topic: $topic,
                    subject_key: $key, title: $title, content: $content, authority: $authority,
                    status: $status, conflict_with: $conflict_with,
                    created_at: current_timestamp(), updated_at: current_timestamp()
                })
                """,
                {
                    **scope, "id": memory_id, "kind": kind, "topic": topic, "key": key,
                    "title": title, "content": content, "authority": authority, "status": status,
                    "conflict_with": user_choice[2] if conflict else "",
                },
            )
            if expires is not None:
                self.db.execute("MATCH (m:Memory {id: $id}) SET m.expires_at = $expires",
                                {"id": memory_id, "expires": expires})
            if replaced:
                self.db.execute(
                    """
                    MATCH (new:Memory {id: $id}), (old:Memory)
                    WHERE old.id IN $replaced
                    SET old.status = 'superseded', old.updated_at = current_timestamp()
                    CREATE (new)-[:SUPERSEDES {
                        reason: 'superseded by newer decision', created_at: current_timestamp()
                    }]->(old)
                    """,
                    {"id": memory_id, "replaced": replaced},
                )
        return {
            "memory_id": memory_id, "status": "success", "recorded_status": status,
            "superseded_id": replaced[0] if replaced else None, "superseded_ids": replaced,
            "conflict_detected": conflict, "repo_id": git["repo_id"], "branch": git["branch"],
            "expires_at": expires.isoformat() + "Z" if expires is not None else None,
        }

    def recall(self, query: str = "", token_budget: int = 1200, repo_path: str | None = None,
               *, graph_only: bool = False) -> dict:
        if not 0 <= token_budget <= MAX_BUDGET:
            raise ValueError(f"token_budget must be between 0 and {MAX_BUDGET}")
        if len(query) > 4096:
            raise ValueError("query must contain at most 4096 characters")
        start = time.perf_counter()
        query_terms = set(terms(query))
        wants_history = bool(query_terms & {
            "previous", "previously", "replaced", "history", "changed", "superseded", "earlier", "prior", "old"
        })
        focused = bool(query.strip()) and not query_terms.intersection(
            {"resume", "continue", "handoff", "handover", "status", "progress", "next", "blockers", "dirty", "modified"})
        git = get_git_context(repo_path, scope_only=focused or graph_only)
        db_start = time.perf_counter()
        scope = {"repo": git["repo_id"], "branch": git["branch"]}
        eligible = f"m.status IN ['active', 'temporary'] AND {LIVE}" if self.db.has_expiry else "m.status = 'active'"
        live = f"AND {LIVE}" if self.db.has_expiry else ""
        with self.db.transaction(read_only=True):
            checkpoints = self.db.execute(
                """
                MATCH (h:Handover)
                WHERE h.repo_id = $repo AND h.branch = $branch AND h.status = 'open'
                RETURN h.agent_name, h.summary, h.next_steps, h.blockers, h.dirty_files
                ORDER BY h.created_at DESC, h.id LIMIT 1
                """,
                scope,
            ).get_all()
            memories = self.db.execute(
                f"""
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch AND {eligible}
                RETURN m.kind, m.subject_key, m.title, m.content, m.authority, m.topic
                ORDER BY m.updated_at DESC, m.id
                """,
                scope,
            ).get_all()
            conflict_count = self.db.execute(
                f"""
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch
                  AND m.status = 'proposed' AND m.conflict_with <> '' {live}
                RETURN count(m)
                """,
                scope,
            ).get_next()[0]
            history = []
            if wants_history:
                history = self.db.execute("""
                    MATCH (m:Memory)-[:SUPERSEDES]->(old:Memory)
                    WHERE m.repo_id=$repo AND m.branch=$branch AND m.status='active'
                      AND old.repo_id=$repo AND old.branch=$branch AND old.status='superseded'
                    RETURN m.title, m.content, old.title, old.content ORDER BY old.updated_at DESC
                """, scope).get_all()
        db_ms = (time.perf_counter() - db_start) * 1000
        try:
            shared, revision = ([], None) if graph_only else shared_rows(git)
        except (ValueError, OSError, RecursionError):
            shared, revision = [], "invalid"
        # Different clients may use different keys for the same background.
        # Only merge titles naming the same component, and keep the original
        # rows available for questions about other details in a design note.
        color_query = bool(query_terms & {"background", "color", "colour", "colors", "colours", "palette", "theme"})
        if not wants_history and (focused or color_query or not query.strip()):
            latest, seen = [], set()
            for row in memories:
                kind, key, title, _, authority, topic = row
                if kind in {"decision", "preference"}:
                    identity = (kind, key, title.casefold() if key == topic else None, authority)
                    component = _background_subject(title)
                    if component is not None:
                        alias = ("background", component, kind, authority)
                        other_details = query_terms & (set(terms(row[3])) - set(terms(title)))
                        if alias in seen and (color_query or not other_details):
                            continue
                        seen.add(alias)
                    if identity in seen:
                        continue
                    seen.add(identity)
                latest.append(row)
            memories = latest
        memories.extend(shared)
        candidates, mode = rank(query, memories)
        background_checkpoint = checkpoints and "background" in terms(checkpoints[0][1])
        if (color_query or (focused and background_checkpoint)) and not wants_history and any(
            kind in {"decision", "preference"} and _background_subject(title) is not None
            for _, _, kind, title, _, _ in candidates
        ):
            checkpoints = []
        if focused and checkpoints:
            # Keep relevant task state, including a mention in the summary.
            fields = " ".join(checkpoints[0][1:4])
            if not checkpoints[0][3] and not query_terms.intersection(terms(fields)):
                checkpoints = []
        sections = []
        remaining = token_budget

        def add(line: str) -> bool:
            nonlocal remaining
            cost = _units(line) + bool(sections)  # Include the line separator.
            if cost > remaining:
                return False
            sections.append(line)
            remaining -= cost
            return True

        # Pack task resumption fields before optional context. Skip oversized items.
        add(f"# Knowledge Brain | {_display(git['repo_name'])} | {_display(git['branch'])}")
        if revision == "invalid":
            add("- Unable to read shared Cortex notes.")
        if checkpoints:
            _, _, next_steps, blockers, _ = checkpoints[0]
            add(f"- Next steps: {_display(next_steps)}")
            if blockers:
                add(f"- Blockers: {_display(blockers)}")
        included = 0
        seen = set()
        optional = 0
        excerpts = 0
        best = 0
        for score, _, kind, title, content, authority in candidates:
            if focused and kind != "constraint" and score < best * 0.72:
                continue
            if (kind, title, content) in seen or (focused and optional >= 4 and kind != "constraint"):
                continue
            seen.add((kind, title, content))
            before = included
            prefix = f"- [{kind.upper()}] {_display(title)} ({authority}): "
            if add(prefix + _display(content)):
                included += 1
            elif focused and query_terms and remaining > _units(prefix) + 24 and kind != "constraint":
                # Quote one complete matching sentence, never silently cut a rule in half.
                parts = re.split(r"(?<=[.!?。！？])\s+|[\r\n]+", content)
                choices = [(len(query_terms.intersection(terms(s))), -i, _display(s))
                           for i, s in enumerate(parts) if _units(s) <= remaining]
                for hits, _, sentence in sorted(choices, reverse=True):
                    if hits and add(prefix + "[excerpt] " + sentence):
                        included += 1
                        excerpts += 1
                        break
            if included > before and kind != "constraint":
                optional += 1
                best = max(best, score)
                if score and kind != "shared":
                    for current, body, retired, prior in history:
                        if (current, body) == (title, content):
                            add(f"- [RETIRED] {_display(retired)}: {_display(prior)}")
                            break
        if checkpoints:
            agent, summary, _, _, _ = checkpoints[0]
            add(f"- Handover from {_display(agent)}: {_display(summary)}")
        if conflict_count:
            add(f"- Authority conflicts pending review: {conflict_count}")
        saved_files = (checkpoints[0][4] or []) if checkpoints else []
        if focused:
            saved_files = [path for path in saved_files if query_terms.intersection(terms(path))]
        included_files = set()
        for filename in saved_files:
            if add(f"- Saved modified file: {_display(filename)}"):
                included_files.add(filename)
        for filename in git["dirty_files"]:
            if filename not in included_files:
                add(f"- Currently modified file: {_display(filename)}")
        context = "\n".join(sections)
        return {
            "context": context,
            "metrics": {
                "retrieval": mode,
                "shared_revision": revision,
                "db_ms": round(db_ms, 3),
                "active_rows": len(memories),
                "context_bytes": token_budget - remaining,
                "budget_unit": "utf8_bytes",
                "budget": token_budget,
                "matched_memories": len(candidates),
                "included_memories": included,
                "excerpts": excerpts,
                "latency_ms": round((time.perf_counter() - start) * 1000, 1),
            },
        }

    def handoff(
        self, summary: str, next_steps: str, blockers: str = "", agent_name: str = "agent",
        repo_path: str | None = None,
    ) -> dict:
        summary = _required(summary, "summary", 16000)
        next_steps = _required(next_steps, "next_steps", 16000)
        agent_name = _required(agent_name, "agent_name", 128)
        if len(blockers) > 16000:
            raise ValueError("blockers must contain at most 16000 characters")
        git = get_git_context(repo_path)
        handover_id = str(uuid.uuid4())
        scope = {"repo": git["repo_id"], "branch": git["branch"]}
        with self.db.transaction():
            self._expired(scope["repo"], delete=True)
            self.db.execute(
                """
                MATCH (h:Handover)
                WHERE h.repo_id = $repo AND h.branch = $branch AND h.status = 'open'
                SET h.status = 'closed'
                """,
                scope,
            )
            self.db.execute(
                """
                CREATE (:Handover {
                    id: $id, repo_id: $repo, branch: $branch, status: 'open',
                    agent_name: $agent, summary: $summary, next_steps: $next_steps,
                    blockers: $blockers, dirty_files: $files, created_at: current_timestamp()
                })
                """,
                {
                    **scope, "id": handover_id, "agent": agent_name, "summary": summary,
                    "next_steps": next_steps, "blockers": blockers.strip(), "files": git["dirty_files"],
                },
            )
        return {
            "handover_id": handover_id, "branch": git["branch"],
            "dirty_files_captured": git["dirty_files"],
        }

    def forget(self, target: str, repo_path: str | None = None, *, all_workspaces: bool = False,
               exact_id: bool = False, dry_run: bool = False, exact_title: bool = False) -> dict:
        target = _required(target, "target", 16000).casefold()
        if all_workspaces and repo_path is not None:
            raise ValueError("Choose either repo_path or all_workspaces")
        if exact_title and (exact_id or all_workspaces):
            raise ValueError("Exact-title deletion requires one workspace and one matching mode")
        if exact_title:
            git = get_git_context(repo_path, include_dirty=False)
            params = {"repo": git["repo_id"], "branch": git["branch"]}
            with self.db.transaction(read_only=dry_run):
                matches = self.db.execute("""
                    MATCH (m:Memory) WHERE m.repo_id=$repo AND m.branch=$branch
                    RETURN m.id, m.title
                """, params).get_all()
                ids = [id_ for id_, title in matches if (title or "").strip().casefold() == target]
                if len(ids) == 1 and not dry_run:
                    self.db.execute("MATCH (m:Memory {id:$id}) DETACH DELETE m", {"id": ids[0]})
            return {
                "status": "ambiguous" if len(ids) > 1 else "preview" if dry_run else "success",
                "scrubbed_memories": len(ids) if len(ids) <= 1 else 0,
                "scrubbed_handovers": 0,
                "matching_ids": ids if len(ids) > 1 else [],
            }
        repo = {} if all_workspaces else {"repo": get_git_context(repo_path, include_dirty=False)["repo_id"]}
        filter_clause = "WHERE m.repo_id = $repo" if repo else ""
        with self.db.transaction(read_only=dry_run):
            matched = {}
            for label, fields, delete in (
                ("Memory", "m.title, m.content, m.topic, m.subject_key, m.conflict_with", "DETACH DELETE"),
                ("Handover", "m.summary, m.next_steps, m.blockers, m.agent_name, m.dirty_files", "DELETE"),
            ):
                if exact_id:
                    scoped = "AND m.repo_id = $repo" if repo else ""
                    ids = [row[0] for row in self.db.execute(
                        f"MATCH (m:{label} {{id:$target}}) WHERE true {scoped} RETURN m.id",
                        {**repo, "target": target},
                    ).get_all()]
                else:
                    rows = self.db.execute(
                        f"MATCH (m:{label}) {filter_clause} RETURN m.id, {fields}", repo,
                    ).get_all()
                    ids = []
                    for row in rows:
                        values = (value for field in row[1:] for value in (field if isinstance(field, list) else [field]))
                        if row[0].casefold() == target or any(target in (value or "").casefold() for value in values):
                            ids.append(row[0])
                if ids and not dry_run:
                    self.db.execute(
                        f"MATCH (m:{label}) WHERE m.id IN $ids {delete} m",
                        {"ids": ids},
                    )
                matched[label] = len(ids)
        return {
            "status": "preview" if dry_run else "success", "scrubbed_memories": matched["Memory"],
            "scrubbed_handovers": matched["Handover"],
        }
