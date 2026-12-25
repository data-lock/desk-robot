"""Durable user teachings. Never store transcripts or execute saved text."""
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from . import semantic

DB = Path(__file__).resolve().parents[1] / "rocky-memory.sqlite3"
SAVE = re.compile(r"\b(remember|wrong|correction|actually|instead|always|from now on|i prefer|when i say|you can find|learn this|i meant|correct that|that's incorrect)\b", re.I)



def edit(operation="list", topic="", value="", source="dashboard"):
    if not isinstance(topic, str) or not isinstance(value, str):
        raise ValueError("Use a text topic and value")
    topic, value = " ".join(topic.split()).casefold(), " ".join(value.split())
    if operation not in ("list", "save", "forget"):
        raise ValueError("Unknown memory action")
    if operation != "list" and not 1 <= len(topic) <= 64:
        raise ValueError("Use a topic of 1 to 64 characters")
    if operation == "save" and not 1 <= len(value) <= 240:
        raise ValueError("Use a memory of 1 to 240 characters")
    with closing(sqlite3.connect(DB, timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS memories(
            topic TEXT PRIMARY KEY, value TEXT, source TEXT, updated TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS memory_vectors(
            topic TEXT PRIMARY KEY, model TEXT NOT NULL, vector BLOB NOT NULL)""")
        if operation in ("save", "forget"):
            db.execute("DELETE FROM memory_vectors WHERE topic=?", (topic,))
        if operation == "save":
            db.execute("INSERT OR REPLACE INTO memories VALUES(?,?,?,CURRENT_TIMESTAMP)",
                       (topic, value, source))
        elif operation == "forget":
            if not db.execute("DELETE FROM memories WHERE topic=?", (topic,)).rowcount:
                raise ValueError("No matching topic")
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM memories ORDER BY updated DESC, rowid DESC")]


def phrases(operation="list", topic="", value=""):
    """Dashboard-only speech substitutions, separate from model-editable facts."""
    if not isinstance(topic, str) or not isinstance(value, str):
        raise ValueError("Use text phrases")
    topic, value = " ".join(topic.split()), " ".join(value.split())
    if operation not in ("list", "save", "forget"):
        raise ValueError("Unknown phrase action")
    if operation == "save":
        if len(topic.split()) < 2 or len(topic) > 64:
            raise ValueError("Include at least two words for context, up to 64 characters")
        if not value or len(value) > 240 or topic.casefold() == value.casefold():
            raise ValueError("Enter a different corrected phrase, up to 240 characters")
    with closing(sqlite3.connect(DB, timeout=1)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS speech_phrases(
            topic TEXT PRIMARY KEY COLLATE NOCASE, value TEXT NOT NULL, updated TEXT)""")
        if operation == "save":
            db.execute("INSERT OR REPLACE INTO speech_phrases VALUES(?,?,CURRENT_TIMESTAMP)", (topic, value))
        elif operation == "forget":
            db.execute("DELETE FROM speech_phrases WHERE topic=?", (topic,))
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM speech_phrases ORDER BY updated DESC")]


def correct_speech(text):
    if not DB.exists():
        return text
    try:
        rules = phrases()
    except sqlite3.Error:
        return text
    if not rules:
        return text
    rules.sort(key=lambda row: -len(row["topic"]))
    patterns = [r"\s+".join(map(re.escape, row["topic"].split())) for row in rules]
    pattern = r"(?<!\w)(?:" + "|".join(f"({p})" for p in patterns) + r")(?!\w)"
    return re.sub(pattern, lambda m: rules[m.lastindex - 1]["value"], text, flags=re.I)


def recall(question):
    if not DB.exists():
        return []
    try:
        rows = edit()
    except sqlite3.Error:
        return []
    words = set(re.findall(r"\w{3,}", question.casefold()))
    words.difference_update("the and are for can how what will should could that this you with from".split())
    scores = semantic.scores(DB, question, rows)

    def rank(row):
        terms = set(re.findall(r"\w+", semantic.document(row["topic"], row["value"]).casefold()))
        return scores.get(row["topic"], 0) + 0.12 * len(words & terms)

    rows.sort(key=rank, reverse=True)
    return [[r["topic"], r["value"]] for r in rows[:16]]


def incomplete_correction(question):
    return bool(re.fullmatch(
        r"(?:no[,. ]+)?(?:(?:you(?:'re| are)|that(?:'s| is)|it(?:'s| is)) )?(?:wrong|incorrect|not right)[.! ]*",
        question.strip().replace("’", "'"), re.I))


def manage(args, question, followup=False):
    op = args.get("operation")
    text = question.replace("’", "'").strip()
    if op == "save":
        blocked = re.search(
            r"\b(don't|do not|never|shouldn't) (save|remember|learn)|\b(do you|what.*you) remember\b"
            r"|\b(password|passcode|api key|access token|pin code)\b", text, re.I)
        if incomplete_correction(text) or blocked or (not followup and not SAVE.search(text)):
            return "Nothing saved. Ask what to remember or correct.", None
    if op == "forget":
        if not re.match(r"^(?:(?:please|can you|could you|rocky)[, ]+)*(forget|delete|remove|erase)\b", text, re.I):
            return "Nothing deleted. Ask first.", None
    if op not in ("save", "forget", "list"):
        return "Unknown operation", None
    rows = edit(op, args.get("topic", ""), args.get("value", ""), "conversation")
    if op == "list":
        return json.dumps(rows[:50], ensure_ascii=False), None
    return ("Saved" if op == "save" else "Forgotten"), None


TOOL = {"type": "function", "function": {
    "name": "personal_memory",
    "description": "List, save or forget durable user teachings. Reuse an existing topic to correct it.",
    "parameters": {"type": "object", "properties": {
        "operation": {"type": "string", "enum": ["list", "save", "forget"]},
        "topic": {"type": "string", "description": "Short stable topic, e.g. weather provider"},
        "value": {"type": "string", "description": "One concise fact or preference, max 240 characters"}
    }, "required": ["operation"], "additionalProperties": False}}}
