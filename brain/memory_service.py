import re
import time
import uuid

from brain.db import Database, get_db
from brain.git_context import get_git_context

WORDS = re.compile(r"[^\W_]+")
MAX_BUDGET = 32768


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

    def remember(
        self, title: str, content: str, topic: str = "general", kind: str = "decision",
        subject_key: str = "", authority: str = "user", origin_trust: str = "direct_user",
        replaces_previous: bool = False, repo_path: str | None = None,
        agent_name: str = "agent",
    ) -> dict:
        title = _required(title, "title", 256)
        content = _required(content, "content", 16000)
        topic = _required(topic, "topic", 128).lower()
        key = _required(subject_key.strip() or topic, "subject_key", 256).lower()
        if kind not in {"decision", "constraint", "failed_attempt", "preference"}:
            raise ValueError("kind must be decision, constraint, failed_attempt, or preference")
        if authority not in {"user", "agent"}:
            raise ValueError("authority must be user or agent")
        if origin_trust not in {"direct_user", "external_untrusted"}:
            raise ValueError("origin_trust must be direct_user or external_untrusted")
        git = get_git_context(repo_path, include_dirty=False)
        scope = {"repo": git["repo_id"], "branch": git["branch"]}
        memory_id = str(uuid.uuid4())
        with self.db.transaction():
            existing = self.db.execute(
                """
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch AND m.subject_key = $key
                  AND m.kind = $kind AND m.status = 'active'
                RETURN m.id, m.authority, m.title ORDER BY m.created_at DESC, m.id
                """,
                {**scope, "key": key, "kind": kind},
            ).get_all()
            user_choice = next((row for row in existing if row[1] == "user"), None)
            conflict = authority == "agent" and user_choice is not None
            status = "proposed" if conflict or origin_trust == "external_untrusted" else "active"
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
        }

    def recall(self, query: str = "", token_budget: int = 1200, repo_path: str | None = None) -> dict:
        if not 0 <= token_budget <= MAX_BUDGET:
            raise ValueError(f"token_budget must be between 0 and {MAX_BUDGET}")
        if len(query) > 4096:
            raise ValueError("query must contain at most 4096 characters")
        start = time.perf_counter()
        git = get_git_context(repo_path)
        scope = {"repo": git["repo_id"], "branch": git["branch"]}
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
                """
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch AND m.status = 'active'
                RETURN m.kind, m.subject_key, m.title, m.content, m.authority, m.topic
                ORDER BY m.updated_at DESC, m.id
                """,
                scope,
            ).get_all()
            conflict_count = self.db.execute(
                """
                MATCH (m:Memory)
                WHERE m.repo_id = $repo AND m.branch = $branch
                  AND m.status = 'proposed' AND m.conflict_with <> ''
                RETURN count(m)
                """,
                scope,
            ).get_next()[0]
        terms = set(WORDS.findall(query.casefold()))
        candidates = []
        for kind, key, title, content, authority, topic in memories:
            metadata = set(WORDS.findall(f"{key} {title} {topic}".casefold()))
            body = set(WORDS.findall(content.casefold()))
            score = 3 * len(terms & metadata) + len(terms & body)
            if terms and not score and kind != "constraint":
                continue
            candidates.append((score, kind == "constraint", kind, title, content, authority))
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)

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
        if checkpoints:
            _, _, next_steps, blockers, _ = checkpoints[0]
            add(f"- Next steps: {_display(next_steps)}")
            if blockers:
                add(f"- Blockers: {_display(blockers)}")
        included = 0
        for _, _, kind, title, content, authority in candidates:
            included += add(f"- [{kind.upper()}] {_display(title)} ({authority}): {_display(content)}")
        if checkpoints:
            agent, summary, _, _, _ = checkpoints[0]
            add(f"- Handover from {_display(agent)}: {_display(summary)}")
        if conflict_count:
            add(f"- Authority conflicts pending review: {conflict_count}")
        saved_files = (checkpoints[0][4] or []) if checkpoints else []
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
                "context_bytes": token_budget - remaining,
                "budget_unit": "utf8_bytes",
                "budget": token_budget,
                "matched_memories": len(candidates),
                "included_memories": included,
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

    def forget(self, target: str, repo_path: str | None = None, *, all_workspaces: bool = False) -> dict:
        target = _required(target, "target", 16000).casefold()
        if all_workspaces and repo_path is not None:
            raise ValueError("Choose either repo_path or all_workspaces")
        repo = {} if all_workspaces else {"repo": get_git_context(repo_path, include_dirty=False)["repo_id"]}
        filter_clause = "WHERE m.repo_id = $repo" if repo else ""
        with self.db.transaction():
            matched = {}
            for label, fields, delete in (
                ("Memory", "m.title, m.content, m.topic, m.subject_key, m.conflict_with", "DETACH DELETE"),
                ("Handover", "m.summary, m.next_steps, m.blockers, m.agent_name, m.dirty_files", "DELETE"),
            ):
                rows = self.db.execute(
                    f"MATCH (m:{label}) {filter_clause} RETURN m.id, {fields}",
                    repo,
                ).get_all()
                ids = []
                for row in rows:
                    values = (value for field in row[1:] for value in (field if isinstance(field, list) else [field]))
                    if row[0].casefold() == target or any(target in (value or "").casefold() for value in values):
                        ids.append(row[0])
                if ids:
                    self.db.execute(
                        f"MATCH (m:{label}) WHERE m.id IN $ids {delete} m",
                        {"ids": ids},
                    )
                matched[label] = len(ids)
        return {
            "status": "success", "scrubbed_memories": matched["Memory"],
            "scrubbed_handovers": matched["Handover"],
        }
