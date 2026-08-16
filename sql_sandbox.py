"""
sql_sandbox.py
---------------
Everything related to the *per-case* SQLite databases that the player
actually queries (as opposed to the app's own user/case database).

Responsibilities:
  - build_case_database(): take the AI-generated `tables` JSON and materialize
    it as a real .db file in case_dbs/
  - run_safe_query(): execute a player-submitted query against that file,
    enforcing a strict read-only sandbox (SELECT / WITH / EXPLAIN only,
    single statement, hard row/time limits, opened in read-only mode so
    even a bypass can't mutate data on disk).
"""

import re
import sqlite3
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CASE_DB_DIR = BASE_DIR / "case_dbs"
CASE_DB_DIR.mkdir(exist_ok=True)

MAX_ROWS_RETURNED = 200
QUERY_TIMEOUT_SECONDS = 5

# Only these statement-leading keywords are ever allowed.
ALLOWED_LEADING_KEYWORDS = {"SELECT", "WITH", "EXPLAIN"}

# Any of these anywhere in the query is an instant reject, even inside a
# SELECT (e.g. no smuggling a write via a CTE or ATTACH).
FORBIDDEN_KEYWORDS = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE",
    "ATTACH", "DETACH", "PRAGMA", "VACUUM", "REINDEX", "TRIGGER",
    "TRANSACTION", "COMMIT", "ROLLBACK", "BEGIN", "GRANT", "REVOKE",
]


class UnsafeQueryError(Exception):
    pass


def _db_path_for_case(case_id: int) -> Path:
    return CASE_DB_DIR / f"case_{case_id}.db"


def build_case_database(case_id: int, tables: list) -> str:
    """
    Create a fresh SQLite file for this case and populate it from the
    AI-generated `tables` structure:
        [{"name": ..., "columns": [{"name","type"}...], "rows": [[...]]}]
    Returns the filesystem path (string) to the new .db file.
    """
    db_path = _db_path_for_case(case_id)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        for table in tables:
            name = _safe_identifier(table["name"])
            cols_sql = ", ".join(
                f'"{_safe_identifier(c["name"])}" {_safe_type(c["type"])}'
                for c in table["columns"]
            )
            cur.execute(f'CREATE TABLE "{name}" ({cols_sql})')

            col_names = [c["name"] for c in table["columns"]]
            placeholders = ", ".join("?" for _ in col_names)
            insert_sql = f'INSERT INTO "{name}" VALUES ({placeholders})'
            for row in table["rows"]:
                # Pad/truncate defensively in case AI output is slightly off.
                fixed_row = list(row) + [None] * (len(col_names) - len(row))
                cur.execute(insert_sql, fixed_row[: len(col_names)])
        conn.commit()
    finally:
        conn.close()

    return str(db_path)


def _safe_identifier(name: str) -> str:
    name = str(name).strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        # sanitize instead of failing outright, keeps generator resilient
        name = re.sub(r"\W", "_", name)
        if not name or name[0].isdigit():
            name = f"col_{name}"
    return name


def _safe_type(sqltype: str) -> str:
    sqltype = str(sqltype).strip().upper()
    allowed = {"INTEGER", "TEXT", "REAL", "NUMERIC", "BLOB"}
    return sqltype if sqltype in allowed else "TEXT"


def validate_query(query: str) -> str:
    """Raise UnsafeQueryError if the query isn't a safe, single read statement."""
    if not query or not query.strip():
        raise UnsafeQueryError("Empty query.")

    q = query.strip()

    # Disallow multiple statements (stacked queries).
    stripped = q.rstrip(";")
    if ";" in stripped:
        raise UnsafeQueryError("Only a single SQL statement is allowed.")

    # Strip trailing semicolon for keyword checks.
    q_check = stripped.strip()

    first_word_match = re.match(r"^([A-Za-z]+)", q_check)
    first_word = first_word_match.group(1).upper() if first_word_match else ""
    if first_word not in ALLOWED_LEADING_KEYWORDS:
        raise UnsafeQueryError(
            "Only SELECT (or WITH ... SELECT) queries are allowed in this sandbox."
        )

    upper_q = q_check.upper()
    for bad in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{bad}\b", upper_q):
            raise UnsafeQueryError(f"'{bad}' is not allowed in the sandbox.")

    return q_check


def run_safe_query(case_id: int, query: str) -> dict:
    """
    Execute a validated, read-only query against the case's SQLite file.
    Returns {"columns": [...], "rows": [[...], ...], "row_count": N, "truncated": bool}
    Raises UnsafeQueryError for disallowed queries, sqlite3.Error for SQL errors.
    """
    safe_query = validate_query(query)
    db_path = _db_path_for_case(case_id)
    if not db_path.exists():
        raise UnsafeQueryError("Case database not found.")

    # Open in read-only mode via URI so even a clever bypass can't write.
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=QUERY_TIMEOUT_SECONDS)
    try:
        conn.execute("PRAGMA query_only = TRUE")
        cur = conn.cursor()
        start = time.time()
        cur.execute(safe_query)
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = []
        truncated = False
        for i, row in enumerate(cur):
            if i >= MAX_ROWS_RETURNED:
                truncated = True
                break
            if time.time() - start > QUERY_TIMEOUT_SECONDS:
                raise UnsafeQueryError("Query timed out.")
            rows.append(list(row))
        return {
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "truncated": truncated,
        }
    finally:
        conn.close()


def get_schema_summary(tables: list) -> list:
    """Small helper for the frontend: table/column names without row data,
    so the UI can render a schema reference panel."""
    return [
        {
            "name": t["name"],
            "columns": [{"name": c["name"], "type": c["type"]} for c in t["columns"]],
        }
        for t in tables
    ]
