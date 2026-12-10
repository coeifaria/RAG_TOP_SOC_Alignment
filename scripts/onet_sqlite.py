"""Quote-aware loader for the O*NET 31.0 MySQL dump files.

The O*NET release ships MySQL DDL + one INSERT per row (values use SQL-standard
'' quote doubling).  We build a local SQLite database under cache/ so that all
downstream steps are plain SQL over an immutable copy of the raw files.

Raw files are never modified.
"""

from __future__ import annotations

import os
import re
import sqlite3
import time

# Tables we need for the prototype (loaded lazily / selectively to keep the
# build fast).  Everything else in db_31_0_mysql is optional.
DEFAULT_TABLES = [
    "occupation_data",
    "task_statements",
    "task_ratings",
    "work_activities",
    "content_model_reference",
    "scales_reference",
    "tasks_to_dwas",
    "gwas_to_iwas",
    "gwas_to_iwas_to_dwas",
    "work_context",
]

TABLE_TO_FILE = {
    "occupation_data": "03_occupation_data.sql",
    "content_model_reference": "01_content_model_reference.sql",
    "scales_reference": "04_scales_reference.sql",
    "task_categories": "10_task_categories.sql",
    "task_statements": "26_task_statements.sql",
    "task_ratings": "27_task_ratings.sql",
    "work_activities": "28_work_activities.sql",
    "tasks_to_dwas": "33_tasks_to_dwas.sql",
    "gwas_to_iwas": "31_gwas_to_iwas.sql",
    "gwas_to_iwas_to_dwas": "32_gwas_to_iwas_to_dwas.sql",
    "work_context": "29_work_context.sql",
    "work_context_categories": "11_work_context_categories.sql",
    # Round 5 (Tasks + Skills + Knowledge) -- skills/knowledge ratings plus
    # the official Skills -> Work Activities relationships.  NOTE: knowledge
    # element ids use the 2.C.* series in this release (not the classic 3.*).
    "knowledge": "22_knowledge.sql",
    "essential_skills": "24_essential_skills.sql",
    "transferable_skills": "25_transferable_skills.sql",
    "essential_skills_to_work_activities": "40_essential_skills_to_work_activities.sql",
    "transferable_skills_to_work_activities": "42_transferable_skills_to_work_activities.sql",
}

_DDL_RE = re.compile(r"CREATE TABLE\s+(\w+)\s*\(", re.I)
_INSERT_RE = re.compile(r"^INSERT INTO\s+(\w+)\s*\(([^)]*)\)\s*VALUES\s*", re.I | re.M)


def _string_end(sql: str, quote_pos: int) -> int:
    """Index just past the closing quote of the string opening at quote_pos.

    Handles '' doubling and MySQL backslash escapes.  Returns -1 if the string
    is never closed.
    """
    j = quote_pos + 1
    n = len(sql)
    while True:
        q2 = sql.find("'", j)
        if q2 == -1:
            return -1
        b, nbs = q2 - 1, 0
        while b >= 0 and sql[b] == "\\":
            nbs += 1
            b -= 1
        if nbs % 2 == 1:  # backslash-escaped quote
            j = q2 + 1
            continue
        if sql[q2 + 1 : q2 + 2] == "'":  # '' doubling
            j = q2 + 2
            continue
        return q2 + 1


def split_statements(sql: str):
    """Yield top-level SQL statements (quote-aware, '' escapes handled)."""
    n = len(sql)
    pos = 0
    while pos < n:
        i = pos
        end = -1
        while True:
            q = sql.find("'", i)
            semi = sql.find(";", i)
            if semi != -1 and (q == -1 or semi < q):
                end = semi
                break
            if q == -1:
                break
            after = _string_end(sql, q)
            if after == -1:  # unterminated string -> rest of file
                rest = sql[pos:].strip()
                if rest:
                    yield rest
                return
            i = after
        if end == -1:
            rest = sql[pos:].strip()
            if rest:
                yield rest
            return
        stmt = sql[pos : end + 1].strip()
        if stmt:
            yield stmt
        pos = end + 1


def _strip_mysql_noise(stmt: str) -> str:
    # /*! ... */; version comments carry no data
    if stmt.startswith("/*!"):
        return ""
    return stmt


def build_db(sql_dir: str, db_path: str, tables=None, log=print,
             reset: bool = True) -> dict:
    tables = list(tables or DEFAULT_TABLES)
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    if reset and os.path.exists(db_path):
        os.remove(db_path)
    _have = set()
    if os.path.exists(db_path):
        _c = sqlite3.connect(db_path)
        _have = {r[0] for r in _c.execute(
            "select name from sqlite_master where type='table'")}
        _c.close()
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    cur = conn.cursor()
    counts = {}

    for table in tables:
        fname = TABLE_TO_FILE.get(table)
        if fname is None:
            raise KeyError(f"no SQL file mapping for table {table}")
        path = os.path.join(sql_dir, fname)
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        t0 = time.time()
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            sql = fh.read()

        ddl_done = False
        batch = []
        rows = 0
        for raw in split_statements(sql):
            stmt = _strip_mysql_noise(raw)
            if not stmt:
                continue
            m = _DDL_RE.match(stmt)
            if m and m.group(1).lower() == table.lower():
                if m.group(1) not in _have:
                    cur.execute(stmt)
                ddl_done = True
                continue
            im = _INSERT_RE.match(stmt)
            if im and im.group(1).lower() == table.lower():
                batch.append(stmt)
                if len(batch) >= 5000:
                    cur.executescript("\n".join(batch))
                    rows += len(batch)
                    batch.clear()
            # other tables' statements are skipped (files are table-scoped)
        if batch:
            cur.executescript("\n".join(batch))
            rows += len(batch)
            batch.clear()
        conn.commit()
        if not ddl_done:
            raise RuntimeError(f"CREATE TABLE for {table} not found in {fname}")
        counts[table] = rows
        log(f"  loaded {table:28s} {rows:>8,d} rows  ({time.time()-t0:5.1f}s)")

    conn.execute("PRAGMA journal_mode=DELETE")
    conn.commit()
    conn.close()
    return counts


# NOTE: Python does not read .Renviron automatically -- see
# openrouter_client.load_dotrenviron().