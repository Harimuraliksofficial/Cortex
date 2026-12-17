"""Inspect a Cortex graph without writing to the database."""

import argparse
import os
from pathlib import Path

from brain.db import DEFAULT_DB_PATH, Database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=os.environ.get("CORTEX_DB_PATH") or DEFAULT_DB_PATH)
    args = parser.parse_args()
    if not Path(args.db).is_file():
        parser.error(f"database file does not exist: {args.db}")
    with Database(args.db, read_only=True) as db:
        for status, count in db.execute(
            "MATCH (m:Memory) RETURN m.status, count(m) ORDER BY m.status"
        ).get_all():
            print(f"{status}: {count}")
        for new, old in db.execute(
            "MATCH (new:Memory)-[:SUPERSEDES]->(old:Memory) RETURN new.title, old.title"
        ).get_all():
            print(f"{new} replaced {old}")


if __name__ == "__main__":
    main()
