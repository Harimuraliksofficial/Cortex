import os
import time
from contextlib import contextmanager
from typing import Any

import kuzu

_current_path = os.path.expanduser("~/.cortex/cortex.kuzu")
_legacy_path = os.path.expanduser("~/.knowledge-brain/brain.kuzu")
DEFAULT_DB_PATH = _legacy_path if not os.path.exists(_current_path) and os.path.isfile(_legacy_path) else _current_path


LEAN_DDL = [
    # 1. Memory node: Active decisions, constraints, failed attempts
    """
    CREATE NODE TABLE IF NOT EXISTS Memory (
        id STRING,
        repo_id STRING,
        branch STRING,
        kind STRING,
        topic STRING,
        subject_key STRING,
        title STRING,
        content STRING,
        status STRING,
        authority STRING,
        conflict_with STRING,
        created_at TIMESTAMP,
        updated_at TIMESTAMP,
        PRIMARY KEY (id)
    );
    """,

    # 2. Handover node: Session checkpoints with live uncommitted files
    """
    CREATE NODE TABLE IF NOT EXISTS Handover (
        id STRING,
        repo_id STRING,
        branch STRING,
        status STRING,
        agent_name STRING,
        summary STRING,
        next_steps STRING,
        blockers STRING,
        dirty_files STRING[],
        created_at TIMESTAMP,
        PRIMARY KEY (id)
    );
    """,

    # 3. Supersession relationship: Explicit lineage when a decision replaces another
    """
    CREATE REL TABLE IF NOT EXISTS SUPERSEDES (
        FROM Memory TO Memory,
        reason STRING,
        created_at TIMESTAMP
    );
    """
]

class Database:
    def __init__(self, db_path: str | None = None, read_only: bool = False):
        self.db_path = os.path.abspath(db_path or os.environ.get("CORTEX_DB_PATH") or DEFAULT_DB_PATH)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        deadline = time.monotonic() + 3
        while True:
            existing = os.path.isfile(self.db_path)
            self.read_only = read_only and existing
            try:
                self.db = kuzu.Database(self.db_path, read_only=self.read_only)
                break
            except RuntimeError as exc:
                if "lock" not in str(exc).lower():
                    raise
                if time.monotonic() >= deadline:
                    raise RuntimeError("Knowledge Brain database is busy. Retry the tool call.") from exc
                time.sleep(0.05)
        try:
            self.conn = kuzu.Connection(self.db)
            if not self.read_only:
                with self.transaction():
                    for statement in LEAN_DDL:
                        self.execute(statement)
                    self.execute("ALTER TABLE Memory ADD IF NOT EXISTS expires_at TIMESTAMP")
            self.has_expiry = not self.read_only or any(
                name == "expires_at" for (name,) in
                self.execute("CALL table_info('Memory') RETURN name").get_all()
            )
        except BaseException:
            self.close()
            raise

    def execute(self, query: str, parameters: dict[str, Any] | None = None):
        return self.conn.execute(query, parameters) if parameters else self.conn.execute(query)

    @contextmanager
    def transaction(self, read_only: bool = False):
        self.execute("BEGIN TRANSACTION READ ONLY" if read_only else "BEGIN TRANSACTION")
        try:
            yield
        except BaseException:
            self.execute("ROLLBACK")
            raise
        else:
            self.execute("COMMIT")

    def close(self):
        try:
            if hasattr(self, "conn"):
                self.conn.close()
        finally:
            self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def get_db(db_path: str | None = None, read_only: bool = False) -> Database:
    return Database(db_path, read_only=read_only)
