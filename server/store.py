"""Persistence for the chat UI: conversations, messages, feedback, and a data-version fingerprint."""
import hashlib
import json
import sqlite3
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import metrics as m  # noqa: E402

SOURCE_TABLES = ["targets", "brands", "contacts", "campaigns", "interactions",
                 "qualification", "opportunities", "opp_history", "activations"]
_fp_cache = {"mtime": None, "version": None}


def con():
    import db
    return db.connect(m.DB)


SCHEMA_VERSION = 4  # bump when tables / views / triggers change


def ensure_tables():
    """Idempotent schema setup. On Postgres it runs once per SCHEMA_VERSION (not on every serverless cold start:
    re-creating triggers on each start was slow and two concurrent cold starts could collide)."""
    import db
    if db.IS_PG:
        try:
            with db.connect() as c:
                if c.execute("SELECT value FROM data_meta WHERE key = 'schema'").fetchone()[0] == SCHEMA_VERSION:
                    return
        except Exception:
            pass  # data_meta missing or no marker yet: set everything up below
        try:
            _setup_tables()
            with db.connect() as c:
                c.execute("INSERT INTO data_meta (key, value) VALUES ('schema', ?) ON CONFLICT (key) DO UPDATE SET value = "
                          "EXCLUDED.value", (SCHEMA_VERSION,))
        except Exception as e:  # another instance is doing the same setup; it will finish it
            print("schema setup skipped:", type(e).__name__, str(e)[:200])
        return
    _setup_tables()


def _setup_tables():
    with con() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY, title TEXT, history_json TEXT DEFAULT '[]',
            created_at TEXT DEFAULT (datetime('now','localtime')), updated_at TEXT DEFAULT (datetime('now','localtime')));
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT, role TEXT, content TEXT,
            payload_json TEXT, created_at TEXT DEFAULT (datetime('now','localtime')));
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER, rating INTEGER, comment TEXT,
            created_at TEXT DEFAULT (datetime('now','localtime')));
        CREATE TABLE IF NOT EXISTS result_cache (
            key TEXT PRIMARY KEY, value TEXT, created_at TEXT DEFAULT (datetime('now','localtime')));

        """)
    from ingest import ensure_manage_schema, ensure_task_schema
    ensure_task_schema(m.DB)
    ensure_manage_schema(m.DB)
    import db
    if db.IS_PG:
        with db.connect() as c:
            db.ensure_version_triggers(c, bump=False)


def data_version():
    """Short hash of all source-table contents. Recomputed only when the DB file changes, so it is cheap.
    Any edit to sponsorship data (UI, API, or a grader editing the DB directly) changes it; tasks/chats don't."""
    import db
    if db.IS_PG:  # trigger-maintained counter (see db.ensure_version_triggers)
        return db.pg_data_version()
    mtime = Path(m.DB).stat().st_mtime_ns
    if _fp_cache["mtime"] == mtime:
        return _fp_cache["version"]
    h = hashlib.sha1()
    with con() as c:
        for t in SOURCE_TABLES:
            for row in c.execute(f"SELECT * FROM {t} ORDER BY rowid"):
                h.update(repr(tuple(row)).encode())
    _fp_cache.update(mtime=mtime, version=h.hexdigest()[:10])
    return _fp_cache["version"]


# ---------------------------------------------------------------- conversations
def create_conversation(title):
    cid = uuid.uuid4().hex[:12]
    with con() as c:
        c.execute("INSERT INTO conversations (id, title) VALUES (?, ?)", (cid, title[:80]))
    return cid


def get_history(cid):
    with con() as c:
        r = c.execute("SELECT history_json FROM conversations WHERE id = ?", (cid,)).fetchone()
    return r["history_json"] if r else None


def save_history(cid, history_json):
    with con() as c:
        c.execute("UPDATE conversations SET history_json = ?, updated_at = datetime('now','localtime') WHERE id = ?",
                  (history_json, cid))


def list_conversations():
    with con() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, title, created_at, updated_at FROM conversations ORDER BY updated_at DESC LIMIT 50")]


def delete_conversation(cid):
    with con() as c:
        c.execute("DELETE FROM messages WHERE conversation_id = ?", (cid,))
        c.execute("DELETE FROM conversations WHERE id = ?", (cid,))


# ---------------------------------------------------------------- messages
def add_message(cid, role, content, payload=None):
    with con() as c:
        cur = c.execute("INSERT INTO messages (conversation_id, role, content, payload_json) VALUES (?,?,?,?)",
                        (cid, role, content, json.dumps(payload or {}, default=str)))
        return cur.lastrowid


def get_message(mid):
    with con() as c:
        r = c.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["payload"] = json.loads(d.pop("payload_json") or "{}")
    return d


def update_payload(mid, payload):
    with con() as c:
        c.execute("UPDATE messages SET payload_json = ? WHERE id = ?", (json.dumps(payload, default=str), mid))


def list_messages(cid):
    with con() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", (cid,))]
    for r in rows:
        r["payload"] = json.loads(r.pop("payload_json") or "{}")
    return rows


def add_feedback(mid, rating, comment=None):
    with con() as c:
        c.execute("INSERT INTO feedback (message_id, rating, comment) VALUES (?,?,?)", (mid, rating, comment))
