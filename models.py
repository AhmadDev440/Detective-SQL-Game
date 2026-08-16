"""
models.py
---------
Data access layer for the main application database (instance/app.db).

We use plain sqlite3 (no ORM) so the whole project has zero heavyweight
dependencies beyond Flask itself. This file owns:
  - schema creation
  - User CRUD (for Flask-Login)
  - Case CRUD (create / list / fetch / update progress / mark solved)
  - QueryLog CRUD (every SQL query a user runs against a case, for progress
    tracking and for showing query history in the UI)

The per-case *mystery* databases (the tables the player actually queries,
e.g. "suspects", "transactions") are completely separate SQLite files
stored in case_dbs/<case_id>.db — see sql_sandbox.py for that.
"""

import sqlite3
import json
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
APP_DB_PATH = BASE_DIR / "instance" / "app.db"


def get_db():
    """Return a new sqlite3 connection to the main app database."""
    APP_DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(APP_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Create all tables for the main app database if they don't exist."""
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            difficulty TEXT NOT NULL,
            title TEXT NOT NULL,
            story TEXT NOT NULL,
            tables_json TEXT NOT NULL,
            solution_json TEXT NOT NULL,
            db_path TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'in_progress',  -- in_progress | solved | failed
            notes TEXT NOT NULL DEFAULT '',
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            solved_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS query_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id INTEGER NOT NULL,
            query_text TEXT NOT NULL,
            was_error INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (case_id) REFERENCES cases (id) ON DELETE CASCADE
        );
        """
    )
    conn.commit()
    conn.close()


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

def create_user(email: str, password_hash: str):
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (email.strip().lower(), password_hash, now_iso()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_user_by_email(email: str):
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(user_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------

def create_case(user_id: int, difficulty: str, title: str, story: str,
                 tables: list, solution: dict, db_path: str):
    conn = get_db()
    try:
        ts = now_iso()
        cur = conn.execute(
            """INSERT INTO cases
               (user_id, difficulty, title, story, tables_json, solution_json,
                db_path, status, notes, attempts, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'in_progress', '', 0, ?, ?)""",
            (
                user_id, difficulty, title, story,
                json.dumps(tables), json.dumps(solution),
                db_path, ts, ts,
            ),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get_case(case_id: int, user_id: int = None):
    conn = get_db()
    try:
        if user_id is not None:
            row = conn.execute(
                "SELECT * FROM cases WHERE id = ? AND user_id = ?", (case_id, user_id)
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_cases_for_user(user_id: int):
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM cases WHERE user_id = ? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def update_case_notes(case_id: int, notes: str):
    conn = get_db()
    try:
        conn.execute(
            "UPDATE cases SET notes = ?, updated_at = ? WHERE id = ?",
            (notes, now_iso(), case_id),
        )
        conn.commit()
    finally:
        conn.close()


def touch_case(case_id: int):
    conn = get_db()
    try:
        conn.execute(
            "UPDATE cases SET updated_at = ? WHERE id = ?", (now_iso(), case_id)
        )
        conn.commit()
    finally:
        conn.close()


def record_attempt(case_id: int, correct: bool):
    conn = get_db()
    try:
        ts = now_iso()
        if correct:
            conn.execute(
                """UPDATE cases
                   SET attempts = attempts + 1, status = 'solved',
                       solved_at = ?, updated_at = ?
                   WHERE id = ?""",
                (ts, ts, case_id),
            )
        else:
            conn.execute(
                "UPDATE cases SET attempts = attempts + 1, updated_at = ? WHERE id = ?",
                (ts, case_id),
            )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Query logs (progress tracking)
# ---------------------------------------------------------------------------

def log_query(case_id: int, query_text: str, was_error: bool):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO query_logs (case_id, query_text, was_error, created_at) "
            "VALUES (?, ?, ?, ?)",
            (case_id, query_text, int(was_error), now_iso()),
        )
        conn.commit()
    finally:
        conn.close()


def get_query_logs(case_id: int, limit: int = 50):
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM query_logs WHERE case_id = ? ORDER BY id DESC LIMIT ?",
            (case_id, limit),
        ).fetchall()
        return [dict(r) for r in rows][::-1]
    finally:
        conn.close()
