"""
ai_generator.py
----------------
Generates a brand-new SQL mystery case as JSON.

Contract (matches the spec exactly):

{
  "difficulty": "easy|medium|hard",
  "story": "...",
  "tables": [
    {"name": "...", "columns": [{"name": "...", "type": "..."}], "rows": [[...], ...]}
  ],
  "solution": {
    "culprit": "...",
    "explanation": "...",
    "sql_steps": ["SELECT ...", "SELECT ..."]
  }
}

Two code paths:

1. REAL AI PATH (used automatically if ANTHROPIC_API_KEY is set in the
   environment): sends the exact prompt required by the spec to the
   Anthropic Messages API and parses the JSON it returns. If the model
   output fails validation, we fall back to the local generator so the
   game never breaks.

2. LOCAL GENERATOR PATH (default, no API key required — this is what
   "mock the API call" means in the spec): builds a new, randomized case
   from templates + a name/detail randomizer, so every playthrough is
   different. It always satisfies the difficulty rules:
     - easy:   single table, straightforward WHERE/ORDER BY
     - medium: requires a JOIN across >= 2 tables
     - hard:   requires subqueries, aggregation (GROUP BY/HAVING/COUNT...),
               and includes red herrings (innocent suspects with
               suspicious-looking but ultimately irrelevant data)

Both paths return the same validated dict shape, so app.py doesn't care
which one produced it.
"""

import os
import json
import random
import re

AI_PROMPT_TEMPLATE = """Generate a SQL mystery case.
Difficulty: {difficulty}
Output valid JSON with:
{{
  "difficulty": "...",
  "story": "...",
  "tables": [
    {{
      "name": "...",
      "columns": [
        {{"name": "...", "type": "..."}}
      ],
      "rows": [
        ["...", "..."]
      ]
    }}
  ],
  "solution": {{
    "culprit": "...",
    "explanation": "...",
    "sql_steps": [
      "SELECT ...",
      "SELECT ..."
    ]
  }}
}}
Rules:
- All data must match the story.
- Case must be solvable only through SQL.
- Medium difficulty requires JOINs.
- Hard difficulty requires subqueries, aggregation, and red herrings.
- Output ONLY JSON."""


class CaseValidationError(Exception):
    pass


def generate_case(difficulty: str) -> dict:
    """Public entry point. Always returns a validated case dict."""
    difficulty = (difficulty or "easy").lower()
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "easy"

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if api_key:
        try:
            case = _generate_via_anthropic(difficulty, api_key)
            _validate_case(case, difficulty)
            return case
        except Exception:
            # Never let a flaky external API break the game — fall back.
            pass

    case = _generate_local(difficulty)
    _validate_case(case, difficulty)
    return case


# ---------------------------------------------------------------------------
# Real AI integration (optional)
# ---------------------------------------------------------------------------

def _generate_via_anthropic(difficulty: str, api_key: str) -> dict:
    import requests

    model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
    prompt = AI_PROMPT_TEMPLATE.format(difficulty=difficulty)

    resp = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 4000,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    text = "".join(
        block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"
    )
    text = text.strip()
    # Strip markdown fences if the model added them despite instructions.
    text = re.sub(r"^```(json)?", "", text.strip())
    text = re.sub(r"```$", "", text.strip())
    return json.loads(text)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_case(case: dict, difficulty: str):
    required_top = {"difficulty", "story", "tables", "solution"}
    if not required_top.issubset(case.keys()):
        raise CaseValidationError("missing top-level keys")
    if not isinstance(case["tables"], list) or len(case["tables"]) == 0:
        raise CaseValidationError("tables must be a non-empty list")
    for t in case["tables"]:
        if "name" not in t or "columns" not in t or "rows" not in t:
            raise CaseValidationError("malformed table")
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", t["name"]):
            raise CaseValidationError("invalid table name")
        for col in t["columns"]:
            if "name" not in col or "type" not in col:
                raise CaseValidationError("malformed column")
    sol = case["solution"]
    if not all(k in sol for k in ("culprit", "explanation", "sql_steps")):
        raise CaseValidationError("malformed solution")
    if difficulty == "medium" and len(case["tables"]) < 2:
        raise CaseValidationError("medium case needs >=2 tables for a JOIN")
    if difficulty == "hard" and len(case["tables"]) < 3:
        raise CaseValidationError("hard case needs >=3 tables")


# ---------------------------------------------------------------------------
# Local generator (default — randomized templates, no external API needed)
# ---------------------------------------------------------------------------

FIRST_NAMES = ["Nora", "Victor", "Elena", "Marcus", "Priya", "Diego", "Sasha",
               "Owen", "Layla", "Theo", "Ingrid", "Rafael", "Mika", "Bruno",
               "Camille", "Aiden", "Yusuf", "Petra", "Leon", "Talia"]
LAST_NAMES = ["Whitfield", "Kowalski", "Duarte", "Nakamura", "Okafor",
              "Lindqvist", "Marchetti", "Delacroix", "Petrov", "Alvarez",
              "Sinclair", "Baptiste", "Novak", "Fontaine", "Yamada"]
LOCATIONS = ["the Ivory Gallery", "Blackwood Manor", "the Emberton Museum",
             "Harborview Casino", "the Velvet Note Jazz Club",
             "Ravensdale University", "the Grand Meridian Hotel",
             "the Copperfield Auction House"]
ITEMS = ["a jade necklace", "a first-edition manuscript", "a diamond brooch",
         "a vintage violin", "a sealed vault of bearer bonds",
         "a rare stamp collection", "a Ming dynasty vase"]


def _random_names(n):
    names = set()
    while len(names) < n:
        names.add(f"{random.choice(FIRST_NAMES)} {random.choice(LAST_NAMES)}")
    return list(names)


def _generate_local(difficulty: str) -> dict:
    if difficulty == "easy":
        return _gen_easy()
    if difficulty == "medium":
        return _gen_medium()
    return _gen_hard()


def _fmt_clock(total_minutes: int) -> str:
    """Format minutes-since-midnight as an HH:MM 24h clock string."""
    total_minutes = total_minutes % (24 * 60)
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _gen_easy() -> dict:
    location = random.choice(LOCATIONS)
    item = random.choice(ITEMS)
    names = _random_names(5)
    culprit = names[0]

    alibi_texts = [
        "Said they left before the item was last seen intact.",
        "Claimed to be in the east wing the entire time.",
        "Said they never went near the display case.",
        "Claimed they arrived after the reception started.",
        "Said they were with security the whole night.",
    ]

    # Build badge in/out times as a base + duration so badge_out is always
    # strictly after badge_in (avoids ever generating an impossible pair).
    rows = []
    culprit_in_minutes = None
    culprit_out_minutes = None
    base = 19 * 60  # 19:00
    for i, name in enumerate(names):
        in_offset = random.randint(0, 150)          # 19:00 - 21:30
        duration = random.randint(45, 150)            # 45 min - 2.5 hr visit
        in_minutes = base + in_offset
        out_minutes = in_minutes + duration
        suspicious = (name == culprit)
        if suspicious:
            culprit_in_minutes = in_minutes
            culprit_out_minutes = out_minutes
        rows.append([
            i + 1, name, _fmt_clock(in_minutes), _fmt_clock(out_minutes),
            "yes" if suspicious else "no",
            alibi_texts[i],
        ])

    # Item's "last seen" moment is picked from inside the culprit's own
    # badge window, so the clue in the story is actually grounded in the
    # data the player can query — not an arbitrary fixed time.
    last_seen_minutes = random.randint(culprit_in_minutes + 5, culprit_out_minutes - 5) \
        if culprit_out_minutes - culprit_in_minutes > 10 else culprit_in_minutes + 5
    last_seen = _fmt_clock(last_seen_minutes)

    story = (
        f"{item.capitalize()} vanished from {location} last night during the "
        f"closing reception. Security logged everyone who badged in and out, "
        f"along with what they claimed they were doing. Staff confirm the item "
        f"was still in its case as of {last_seen}. One of the five guests logged "
        f"an alibi that doesn't hold up against the entry log for that time. "
        f"Find the guest whose story contradicts the record."
    )

    tables = [{
        "name": "guests",
        "columns": [
            {"name": "id", "type": "INTEGER"},
            {"name": "name", "type": "TEXT"},
            {"name": "badge_in", "type": "TEXT"},
            {"name": "badge_out", "type": "TEXT"},
            {"name": "near_display_case", "type": "TEXT"},
            {"name": "alibi", "type": "TEXT"},
        ],
        "rows": rows,
    }]

    explanation = (
        f"{culprit} is the only guest logged as having been near the display "
        f"case ('near_display_case' = 'yes'), and their badge log places them "
        f"on-site from {_fmt_clock(culprit_in_minutes)} to {_fmt_clock(culprit_out_minutes)} — "
        f"spanning the {last_seen} last-seen time — which directly contradicts "
        f"their alibi."
    )
    sql_steps = [
        "SELECT * FROM guests;",
        "SELECT name, alibi FROM guests WHERE near_display_case = 'yes';",
    ]
    return {
        "difficulty": "easy",
        "story": story,
        "tables": tables,
        "solution": {"culprit": culprit, "explanation": explanation, "sql_steps": sql_steps},
    }


def _gen_medium() -> dict:
    location = random.choice(LOCATIONS)
    item = random.choice(ITEMS)
    names = _random_names(6)
    culprit = names[0]
    story = (
        f"{item.capitalize()} was stolen from {location}. Investigators pulled "
        f"the guest list and the keycard access log from that night, stored in "
        f"two separate tables. Join them to find out who accessed the restricted "
        f"vault room — that person is the only one who could have taken it, and "
        f"they don't appear on the vault's authorized-access list."
    )

    suspects_rows = []
    for i, name in enumerate(names):
        role = random.choice(["Guest", "Staff", "Contractor", "Vendor"])
        authorized = "yes" if name != culprit else "no"
        suspects_rows.append([i + 1, name, role, authorized])

    access_rows = []
    aid = 1
    for i, name in enumerate(names):
        rooms = ["Lobby", "Gallery Hall"]
        if name == culprit:
            rooms.append("Vault Room")
        elif i == 1:
            rooms.append("Vault Room")  # decoy: authorized person also entered vault
        for room in rooms:
            access_rows.append([aid, names.index(name) + 1, room, f"{20 + aid % 3}:{(aid*13)%60:02d}"])
            aid += 1

    tables = [
        {
            "name": "suspects",
            "columns": [
                {"name": "id", "type": "INTEGER"},
                {"name": "name", "type": "TEXT"},
                {"name": "role", "type": "TEXT"},
                {"name": "vault_authorized", "type": "TEXT"},
            ],
            "rows": suspects_rows,
        },
        {
            "name": "access_log",
            "columns": [
                {"name": "id", "type": "INTEGER"},
                {"name": "suspect_id", "type": "INTEGER"},
                {"name": "room", "type": "TEXT"},
                {"name": "time", "type": "TEXT"},
            ],
            "rows": access_rows,
        },
    ]

    explanation = (
        f"Joining access_log to suspects on suspect_id shows two people entered "
        f"the Vault Room, but only {culprit} did so without being on the "
        f"authorized list (vault_authorized = 'no'). That makes them the thief."
    )
    sql_steps = [
        "SELECT s.name, a.room, s.vault_authorized "
        "FROM access_log a JOIN suspects s ON a.suspect_id = s.id "
        "WHERE a.room = 'Vault Room';",
        "SELECT s.name FROM access_log a JOIN suspects s ON a.suspect_id = s.id "
        "WHERE a.room = 'Vault Room' AND s.vault_authorized = 'no';",
    ]
    return {
        "difficulty": "medium",
        "story": story,
        "tables": tables,
        "solution": {"culprit": culprit, "explanation": explanation, "sql_steps": sql_steps},
    }


def _gen_hard() -> dict:
    location = random.choice(LOCATIONS)
    item = random.choice(ITEMS)
    names = _random_names(7)
    culprit = names[0]
    story = (
        f"{item.capitalize()} disappeared from {location} sometime during a "
        f"three-day charity auction. You have three tables: the suspect list, "
        f"every transaction made on-site (many suspects paid for things, which "
        f"is mostly irrelevant), and the room-access log across all three days. "
        f"The thief is the only suspect who (a) entered the storage room on more "
        f"than one occasion, and (b) made no legitimate purchases at all — "
        f"everyone else either only entered once, or made at least one purchase "
        f"to cover their presence. Some suspects have large, suspicious-looking "
        f"transactions that are red herrings and don't matter."
    )

    suspects_rows = [[i + 1, name] for i, name in enumerate(names)]

    # Transactions: give everyone except the culprit at least one purchase.
    # Add a couple of big/odd-looking purchases as red herrings.
    transactions_rows = []
    tid = 1
    amounts_pool = [12.50, 45.00, 980.00, 3.25, 210.75, 15.00, 1500.00, 60.00]
    for i, name in enumerate(names):
        if name == culprit:
            continue  # thief made zero purchases — key clue
        num_purchases = 1 if i != 1 else 2  # one suspect has 2 purchases (red herring: looks busy)
        for _ in range(num_purchases):
            amt = random.choice(amounts_pool)
            transactions_rows.append([tid, i + 1, amt, "auction item"])
            tid += 1
    # Extra big red-herring purchase for a clearly innocent suspect
    transactions_rows.append([tid, 3, 2200.00, "antique clock (red herring)"])

    access_rows = []
    aid = 1
    for i, name in enumerate(names):
        if name == culprit:
            visits = 3  # entered storage room multiple times
        elif i == 2:
            visits = 1  # red herring: entered once, but has a big purchase covering them
        else:
            visits = random.choice([0, 1])
        for v in range(visits):
            access_rows.append([aid, i + 1, "Storage Room", f"Day {v+1}", f"{18+v}:{(aid*17)%60:02d}"])
            aid += 1
        # everyone also wanders the main hall at least once (noise)
        access_rows.append([aid, i + 1, "Main Hall", "Day 1", f"{10+i}:00"])
        aid += 1

    tables = [
        {
            "name": "suspects",
            "columns": [
                {"name": "id", "type": "INTEGER"},
                {"name": "name", "type": "TEXT"},
            ],
            "rows": suspects_rows,
        },
        {
            "name": "transactions",
            "columns": [
                {"name": "id", "type": "INTEGER"},
                {"name": "suspect_id", "type": "INTEGER"},
                {"name": "amount", "type": "REAL"},
                {"name": "description", "type": "TEXT"},
            ],
            "rows": transactions_rows,
        },
        {
            "name": "access_log",
            "columns": [
                {"name": "id", "type": "INTEGER"},
                {"name": "suspect_id", "type": "INTEGER"},
                {"name": "room", "type": "TEXT"},
                {"name": "day", "type": "TEXT"},
                {"name": "time", "type": "TEXT"},
            ],
            "rows": access_rows,
        },
    ]

    explanation = (
        f"Grouping access_log by suspect for room = 'Storage Room' shows who "
        f"entered more than once. Cross-referencing that with a subquery of "
        f"suspects who have zero rows in transactions narrows it to one person: "
        f"{culprit}, who entered the storage room multiple times and never "
        f"purchased anything — everyone else either entered once or paid for "
        f"something to explain their presence. The large purchases from other "
        f"suspects are red herrings."
    )
    sql_steps = [
        "SELECT suspect_id, COUNT(*) AS visits FROM access_log "
        "WHERE room = 'Storage Room' GROUP BY suspect_id HAVING COUNT(*) > 1;",
        "SELECT s.name FROM suspects s WHERE s.id NOT IN "
        "(SELECT DISTINCT suspect_id FROM transactions);",
        "SELECT s.name FROM suspects s "
        "WHERE s.id IN (SELECT suspect_id FROM access_log WHERE room = 'Storage Room' "
        "GROUP BY suspect_id HAVING COUNT(*) > 1) "
        "AND s.id NOT IN (SELECT DISTINCT suspect_id FROM transactions);",
    ]
    return {
        "difficulty": "hard",
        "story": story,
        "tables": tables,
        "solution": {"culprit": culprit, "explanation": explanation, "sql_steps": sql_steps},
    }
