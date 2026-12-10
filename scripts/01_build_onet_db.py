#!/usr/bin/env python
"""Step 1: build cache/onet31.sqlite from the raw O*NET 31.0 MySQL dump.

Usage:
    uv run --with numpy --with requests python scripts/01_build_onet_db.py
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from onet_sqlite import DEFAULT_TABLES, build_db  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQL_DIR = os.path.join(ROOT, "db_31_0_mysql", "db_31_0_mysql")
DB_PATH = os.path.join(ROOT, "cache", "onet31.sqlite")
STAMP = os.path.join(ROOT, "cache", "onet31_build.json")


def file_hash(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    import argparse
    from onet_sqlite import TABLE_TO_FILE
    ap = argparse.ArgumentParser()
    ap.add_argument("--append", action="store_true",
                    help="add tables to the existing db instead of rebuilding")
    ap.add_argument("--tables", nargs="*", default=None)
    args = ap.parse_args()

    print(f"SQL dir : {SQL_DIR}")
    print(f"SQLite  : {DB_PATH}")
    if not os.path.isdir(SQL_DIR):
        print("ERROR: O*NET SQL directory not found", file=sys.stderr)
        return 1

    tables = args.tables or DEFAULT_TABLES
    counts = build_db(SQL_DIR, DB_PATH, tables=tables, reset=not args.append)

    stamps = json.load(open(STAMP, encoding="utf-8")) \
        if args.append and os.path.exists(STAMP) else {"source_sha256": {}, "tables": {}}
    stamps.setdefault("tables", {})
    stamps.setdefault("source_sha256", {})
    for t in tables:
        stamps["source_sha256"][t] = file_hash(
            os.path.join(SQL_DIR, TABLE_TO_FILE[t]))
    hashes = stamps["source_sha256"]
    stamps["tables"].update(counts)
    stamp = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "onet_release": "31.0 (August 2026)",
        "sql_dir": SQL_DIR,
        "tables": stamps["tables"],
        "source_sha256": hashes,
    }
    os.makedirs(os.path.dirname(STAMP), exist_ok=True)
    with open(STAMP, "w", encoding="utf-8") as fh:
        json.dump(stamp, fh, indent=2)

    print("\nRow counts (INSERT statements executed):")
    for k, v in counts.items():
        print(f"  {k:28s} {v:>8,d}")
    print(f"\nBuild stamp written to {STAMP}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())