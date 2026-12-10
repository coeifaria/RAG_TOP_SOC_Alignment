#!/usr/bin/env python
"""Step 0: Build cache/onet31_supplement.sqlite with O*NET 31.0 Job Zones tables.

Does NOT modify cache/onet31.sqlite or scripts/onet_sqlite.py.
Reuses SQL statement parsing helpers from scripts/onet_sqlite.py.

Usage:
  uv run --with numpy --with requests python scripts/93_build_onet_supplement.py
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import onet_sqlite  # noqa: E402

SQL_DIR = ROOT / "db_31_0_mysql" / "db_31_0_mysql"
DB_PATH = ROOT / "cache" / "onet31_supplement.sqlite"
STAMP_PATH = ROOT / "cache" / "onet31_supplement_build.json"

SUPPLEMENT_TABLES = {
    "job_zone_reference": "02_job_zone_reference.sql",
    "job_zones": "21_job_zones.sql",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_supplement_db(
    sql_dir: Path = SQL_DIR,
    db_path: Path = DB_PATH,
    stamp_path: Path = STAMP_PATH,
) -> dict:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    cur = conn.cursor()

    table_counts: dict[str, int] = {}
    source_files: dict[str, dict] = {}

    for table, fname in SUPPLEMENT_TABLES.items():
        sql_path = sql_dir / fname
        if not sql_path.is_file():
            raise FileNotFoundError(f"Missing O*NET SQL file: {sql_path}")
        sql_text = sql_path.read_text(encoding="utf-8", errors="replace")

        ddl_done = False
        batch: list[str] = []
        rows = 0
        for raw in onet_sqlite.split_statements(sql_text):
            stmt = onet_sqlite._strip_mysql_noise(raw)
            if not stmt:
                continue
            m = onet_sqlite._DDL_RE.match(stmt)
            if m and m.group(1).lower() == table.lower():
                cur.execute(stmt)
                ddl_done = True
                continue
            im = onet_sqlite._INSERT_RE.match(stmt)
            if im and im.group(1).lower() == table.lower():
                batch.append(stmt)
                if len(batch) >= 5000:
                    cur.executescript("\n".join(batch))
                    rows += len(batch)
                    batch.clear()
        if batch:
            cur.executescript("\n".join(batch))
            rows += len(batch)
            batch.clear()
        conn.commit()
        if not ddl_done:
            raise RuntimeError(f"CREATE TABLE for {table} not found in {sql_path}")

        table_counts[table] = rows
        source_files[table] = {
            "path": str(sql_path.relative_to(ROOT)) if sql_path.is_relative_to(ROOT) else str(sql_path),
            "sha256": sha256_file(sql_path),
        }

    conn.execute("PRAGMA journal_mode=DELETE")
    conn.commit()
    conn.close()

    stamp = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "onet_release": "31.0 (August 2026)",
        "db_path": str(db_path.relative_to(ROOT)) if db_path.is_relative_to(ROOT) else str(db_path),
        "db_sha256": sha256_file(db_path),
        "tables": table_counts,
        "sources": source_files,
    }
    stamp_path.write_text(json.dumps(stamp, indent=2), encoding="utf-8")
    return stamp


def main() -> int:
    stamp = build_supplement_db()
    print(json.dumps(stamp, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
