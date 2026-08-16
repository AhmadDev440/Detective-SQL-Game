# 🔎 SQL Detective

A full-stack web game where every case is a brand-new, randomly generated
murder-mystery-style puzzle that can only be solved by writing SQL queries
against a real SQLite database.

- **Backend:** Python + Flask
- **Frontend:** vanilla HTML / CSS / JavaScript (no build step, no frameworks)
- **Database:** SQLite — one main app database (`instance/app.db`) for users
  and case metadata, plus one **fresh SQLite file per case** (`case_dbs/`)
  that holds the actual mystery data the player queries
- **Auth:** hashed passwords (Werkzeug's `scrypt`-based hasher) + signed
  session cookies (rolled by hand with Flask's `session`, no extra auth
  library required)
- **AI case generator:** pluggable — uses the real Anthropic API if you set
  `ANTHROPIC_API_KEY`, otherwise falls back automatically to a built-in
  local generator that randomizes names/locations/data so every case is
  still unique (this is the "mock" path — the game works fully out of the
  box with zero API keys)

---

## 1. File structure

```
sql_detective/
├── app.py                  # Flask app: routes, auth, all API endpoints
├── models.py                # sqlite3 data layer: users, cases, query_logs
├── ai_generator.py          # AI case generator (real API + local fallback)
├── sql_sandbox.py           # Per-case DB creation + safe read-only query runner
├── requirements.txt
├── .env.example              # Copy to .env to configure secret key / API key
├── instance/
│   └── app.db                # created automatically on first run (users/cases)
├── case_dbs/
│   └── case_<id>.db          # created automatically per generated case
├── templates/
│   ├── login.html
│   ├── signup.html
│   ├── dashboard.html
│   └── game.html
└── static/
    ├── css/
    │   └── style.css
    └── js/
        ├── auth.js            # login/signup form handling
        ├── dashboard.js        # case list + "generate new case"
        └── game.js              # SQL editor, results, culprit submission, autosave
```

---

## 2. Setup & run

```bash
cd sql_detective

# 1. Create a virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. (Optional) configure environment
cp .env.example .env
# Edit .env if you want to set a real SECRET_KEY or plug in a real
# ANTHROPIC_API_KEY for AI-generated cases. Not required to play.

# 4. Run the app
python3 app.py
```

Then open **http://127.0.0.1:5000** in your browser.

The SQLite databases (`instance/app.db` and everything in `case_dbs/`) are
created automatically the first time you run the app — no manual DB setup
needed.

---

## 3. How to play

1. **Sign up** with an email + password (min. 8 characters).
2. On the **Dashboard**, pick a difficulty (Easy / Medium / Hard) and click
   **Generate New Case**. This calls `/generate_case`, which:
   - asks the AI generator (real API or local fallback) for a new mystery
   - stores the case (story, schema, solution) in `instance/app.db`
   - builds a brand-new SQLite file in `case_dbs/` populated with that
     case's tables and rows
3. On the **Case page**:
   - Read the story and the schema reference panel.
   - Write **SELECT** queries in the SQL editor and click **Run Query**
     (or Ctrl/Cmd+Enter) to investigate the data.
   - Your query history is saved and shown below the results.
   - Your free-text notes autosave as you type.
   - When you think you know who did it, type their full name into
     **Submit Culprit** and click **Accuse**. A correct guess reveals the
     full explanation and the official solving SQL steps; a wrong guess
     lets you keep investigating.
4. Go back to the **Dashboard** any time — every case you've started is
   listed there with its status (`In Progress` / `Solved`), so you can
   resume exactly where you left off.

---

## 4. API endpoints

| Method | Path                     | Auth | Description |
|--------|--------------------------|------|-------------|
| POST   | `/api/signup`             | –    | Create account (email + password), starts session |
| POST   | `/api/login`               | –    | Log in, starts session |
| POST   | `/api/logout`               | ✔    | Clear session |
| POST   | `/generate_case`             | ✔    | Generate a new AI case + build its sandbox DB |
| GET    | `/get_cases`                   | ✔    | List all of the current user's cases |
| GET    | `/case/<id>/state`               | ✔    | Full state for one case: story, schema, notes, query history |
| POST   | `/run_query`                       | ✔    | Execute a read-only SQL query against a case's sandbox DB |
| POST   | `/save_progress`                     | ✔    | Autosave free-text investigator notes |
| POST   | `/submit_culprit`                       | ✔    | Check a culprit guess; records the attempt and updates case status |

All game routes require an active login session and are scoped to
`current_user` — you can never see or query another user's case.

---

## 5. Security notes

- **Passwords** are hashed with Werkzeug's `generate_password_hash`
  (scrypt), never stored or logged in plaintext.
- **SQL sandbox** (`sql_sandbox.py`) enforces, per submitted query:
  - only a single statement (no stacked `;`-separated queries)
  - must start with `SELECT`, `WITH`, or `EXPLAIN`
  - hard-blocks `INSERT`/`UPDATE`/`DELETE`/`DROP`/`ALTER`/`CREATE`/`ATTACH`/
    `PRAGMA`/`VACUUM`/transaction keywords, etc., anywhere in the query
  - the case's SQLite file is opened in **read-only mode** at the OS/driver
    level (`file:...?mode=ro` + `PRAGMA query_only = TRUE`), so even a
    parser bypass can't mutate data
  - results are capped (200 rows) and queries are time-boxed
- **Session cookies** are HTTPOnly + SameSite=Lax.
- Every API route checks that the requested case belongs to the logged-in
  user before touching it.

---

## 6. Difficulty rules (enforced by the generator)

- **Easy** — single table, solvable with a plain `WHERE` / `ORDER BY`.
- **Medium** — at least two tables; the intended solution requires a `JOIN`.
- **Hard** — at least three tables; the intended solution requires
  subqueries **and** aggregation (`GROUP BY` / `HAVING` / `COUNT`), and the
  data includes red herrings (suspects with suspicious-looking but
  ultimately irrelevant transactions/visits).

Every generated case is validated (`ai_generator._validate_case`) before
being saved, and — for the local generator — is guaranteed to be uniquely
solvable by its own bundled `solution.sql_steps`.

---

## 7. Using a real AI model instead of the local generator

By default, no API key is required — `ai_generator.py` builds fresh,
randomized cases locally so the game works immediately.

To use a real LLM instead, set in `.env`:

```
ANTHROPIC_API_KEY=sk-ant-...
ANTHROPIC_MODEL=claude-sonnet-4-6
```

`generate_case()` will then send the exact required prompt to the
Anthropic Messages API, parse the JSON it returns, validate it against the
same schema/difficulty rules, and use it — automatically falling back to
the local generator if the API call fails or returns invalid JSON, so the
game never breaks even if the API is unreachable.
