"""
app.py
------
SQL Detective — Flask application entry point.

Wires together:
  - Session-based authentication (register/login/logout, hashed passwords
    via werkzeug.security). We roll this ourselves with Flask's signed
    session cookie rather than pulling in Flask-Login, so the project has
    zero exotic dependencies beyond Flask itself.
  - Page routes (login, signup, dashboard, game)
  - JSON API routes:
        POST /api/signup
        POST /api/login
        POST /api/logout
        POST /generate_case
        POST /run_query
        POST /save_progress
        GET  /get_cases
        POST /submit_culprit
        GET  /case/<id>/state
"""

import json
import os
import re
from functools import wraps
from pathlib import Path

from flask import Flask, request, jsonify, render_template, redirect, url_for, session, g
from werkzeug.security import generate_password_hash, check_password_hash

import models
import ai_generator
import sql_sandbox

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # python-dotenv is optional; env vars can be set another way

BASE_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-change-me")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

with app.app_context():
    models.init_db()


# ---------------------------------------------------------------------------
# Auth helpers (hand-rolled session auth — no external auth library needed)
# ---------------------------------------------------------------------------

def _load_current_user():
    if "user" not in g:
        user_id = session.get("user_id")
        g.user = models.get_user_by_id(user_id) if user_id else None
    return g.user


def login_required(view):
    """Route decorator: requires a logged-in session.
    API-style paths get a JSON 401; page routes redirect to /login."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _load_current_user():
            if request.path.startswith(("/api", "/generate_case", "/run_query",
                                          "/save_progress", "/get_cases",
                                          "/submit_culprit", "/case/")):
                return jsonify({"error": "Authentication required."}), 401
            return redirect(url_for("login_page"))
        return view(*args, **kwargs)
    return wrapped


def _valid_email(email: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or ""))


@app.context_processor
def inject_user():
    return {"current_user": _load_current_user()}


# ---------------------------------------------------------------------------
# Page routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    if _load_current_user():
        return redirect(url_for("dashboard_page"))
    return redirect(url_for("login_page"))


@app.route("/login")
def login_page():
    if _load_current_user():
        return redirect(url_for("dashboard_page"))
    return render_template("login.html")


@app.route("/signup")
def signup_page():
    if _load_current_user():
        return redirect(url_for("dashboard_page"))
    return render_template("signup.html")


@app.route("/dashboard")
@login_required
def dashboard_page():
    return render_template("dashboard.html", email=_load_current_user()["email"])


@app.route("/case/<int:case_id>")
@login_required
def game_page(case_id):
    user = _load_current_user()
    case = models.get_case(case_id, user_id=user["id"])
    if not case:
        return redirect(url_for("dashboard_page"))
    return render_template("game.html", case_id=case_id, email=user["email"])


# ---------------------------------------------------------------------------
# Auth API
# ---------------------------------------------------------------------------

@app.route("/api/signup", methods=["POST"])
def api_signup():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""

    if not _valid_email(email):
        return jsonify({"error": "Please enter a valid email address."}), 400
    if len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters."}), 400
    if models.get_user_by_email(email):
        return jsonify({"error": "An account with that email already exists."}), 409

    password_hash = generate_password_hash(password)
    user_id = models.create_user(email, password_hash)
    session.clear()
    session["user_id"] = user_id
    return jsonify({"ok": True, "email": email})


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip()
    password = data.get("password") or ""

    row = models.get_user_by_email(email)
    if not row or not check_password_hash(row["password_hash"], password):
        return jsonify({"error": "Invalid email or password."}), 401

    session.clear()
    session["user_id"] = row["id"]
    return jsonify({"ok": True, "email": row["email"]})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Game API
# ---------------------------------------------------------------------------

@app.route("/generate_case", methods=["POST"])
@login_required
def generate_case():
    """Generate a brand new case via the AI generator, persist it, and
    materialize a fresh SQLite sandbox database for it."""
    user = _load_current_user()
    data = request.get_json(silent=True) or {}
    difficulty = (data.get("difficulty") or "easy").lower()
    if difficulty not in ("easy", "medium", "hard"):
        return jsonify({"error": "difficulty must be easy, medium, or hard"}), 400

    case_json = ai_generator.generate_case(difficulty)
    title = f"The {case_json['difficulty'].capitalize()} Case"

    # Insert case row first (without db_path) to get an id, then build the
    # sandbox DB keyed by that id, then store the path.
    case_id = models.create_case(
        user_id=user["id"],
        difficulty=case_json["difficulty"],
        title=title,
        story=case_json["story"],
        tables=case_json["tables"],
        solution=case_json["solution"],
        db_path="",
    )
    db_path = sql_sandbox.build_case_database(case_id, case_json["tables"])

    conn = models.get_db()
    conn.execute("UPDATE cases SET db_path = ? WHERE id = ?", (db_path, case_id))
    conn.commit()
    conn.close()

    return jsonify({
        "ok": True,
        "case_id": case_id,
        "difficulty": case_json["difficulty"],
        "title": title,
        "story": case_json["story"],
        "schema": sql_sandbox.get_schema_summary(case_json["tables"]),
    })


@app.route("/get_cases", methods=["GET"])
@login_required
def get_cases():
    user = _load_current_user()
    cases = models.list_cases_for_user(user["id"])
    out = [{
        "id": c["id"], "title": c["title"], "difficulty": c["difficulty"],
        "status": c["status"], "attempts": c["attempts"],
        "created_at": c["created_at"], "updated_at": c["updated_at"],
        "solved_at": c["solved_at"],
    } for c in cases]
    return jsonify({"ok": True, "cases": out})


@app.route("/case/<int:case_id>/state", methods=["GET"])
@login_required
def case_state(case_id):
    user = _load_current_user()
    case = models.get_case(case_id, user_id=user["id"])
    if not case:
        return jsonify({"error": "Case not found."}), 404
    tables = json.loads(case["tables_json"])
    logs = models.get_query_logs(case_id)
    return jsonify({
        "ok": True,
        "case": {
            "id": case["id"], "title": case["title"], "difficulty": case["difficulty"],
            "story": case["story"], "status": case["status"], "attempts": case["attempts"],
            "notes": case["notes"], "schema": sql_sandbox.get_schema_summary(tables),
        },
        "query_history": [
            {"query": l["query_text"], "was_error": bool(l["was_error"]), "created_at": l["created_at"]}
            for l in logs
        ],
    })


@app.route("/run_query", methods=["POST"])
@login_required
def run_query():
    user = _load_current_user()
    data = request.get_json(silent=True) or {}
    case_id = data.get("case_id")
    query = data.get("query") or ""

    case = models.get_case(case_id, user_id=user["id"])
    if not case:
        return jsonify({"error": "Case not found."}), 404

    try:
        result = sql_sandbox.run_safe_query(case_id, query)
        models.log_query(case_id, query, was_error=False)
        models.touch_case(case_id)
        return jsonify({"ok": True, "result": result})
    except sql_sandbox.UnsafeQueryError as e:
        models.log_query(case_id, query, was_error=True)
        return jsonify({"ok": False, "error": str(e)}), 400
    except Exception as e:
        models.log_query(case_id, query, was_error=True)
        return jsonify({"ok": False, "error": f"SQL error: {e}"}), 400


@app.route("/save_progress", methods=["POST"])
@login_required
def save_progress():
    user = _load_current_user()
    data = request.get_json(silent=True) or {}
    case_id = data.get("case_id")
    notes = data.get("notes", "")

    case = models.get_case(case_id, user_id=user["id"])
    if not case:
        return jsonify({"error": "Case not found."}), 404

    models.update_case_notes(case_id, notes)
    return jsonify({"ok": True})


@app.route("/submit_culprit", methods=["POST"])
@login_required
def submit_culprit():
    user = _load_current_user()
    data = request.get_json(silent=True) or {}
    case_id = data.get("case_id")
    guess = (data.get("culprit") or "").strip().lower()

    case = models.get_case(case_id, user_id=user["id"])
    if not case:
        return jsonify({"error": "Case not found."}), 404

    solution = json.loads(case["solution_json"])
    correct_name = solution["culprit"].strip().lower()
    is_correct = guess == correct_name and guess != ""

    models.record_attempt(case_id, is_correct)

    response = {"ok": True, "correct": is_correct}
    if is_correct:
        response["explanation"] = solution["explanation"]
        response["sql_steps"] = solution["sql_steps"]
    return jsonify(response)


if __name__ == "__main__":
    app.run(debug=True, port=5000)
