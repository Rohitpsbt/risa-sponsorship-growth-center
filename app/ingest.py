"""Load Sponsor Dataset.xlsx into SQLite, cleaned and deduplicated.

Run: .venv/bin/python app/ingest.py   (rebuilds data/risa.db, keeps tasks)
"""
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import db

ROOT = Path(__file__).resolve().parent.parent
XLSX = ROOT / "Sponsor Dataset.xlsx"
DB = ROOT / "data" / "risa.db"

# sheet -> (table name, id column used for dedup)
SHEETS = {
    "Event": ("event", None),
    "Targets": ("targets", "target_version"),
    "Brands": ("brands", "brand_id"),
    "Sponsor contacts": ("contacts", "contact_id"),
    "Sponsor campaigns": ("campaigns", "sponsor_campaign_id"),
    "Sponsor interactions": ("interactions", "interaction_id"),
    "Brand qualification": ("qualification", "history_id"),
    "Partner opportunities": ("opportunities", "opportunity_id"),
    "Opportunity history": ("opp_history", "history_id"),
    "Sponsor activations": ("activations", "activation_id"),
}
DATE_HINTS = ("_at", "history_start", "history_end")


def to_ts(v):
    """Excel serial or datetime -> 'YYYY-MM-DD HH:MM:SS' (IST, naive)."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, str) and v.strip().replace(".", "", 1).isdigit():
        v = float(v)  # Excel serial number exported as text (e.g. from a CSV)
    if isinstance(v, (int, float)):
        v = datetime(1899, 12, 30) + timedelta(days=float(v))
    ts = pd.Timestamp(v)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Kolkata").tz_localize(None)
    return ts.round("s").strftime("%Y-%m-%d %H:%M:%S")


VIEWS = {
    # Current state = latest full-state version per entity (dedup-safe via ROW_NUMBER, not a join on history_id).
    "opp_current": """SELECT h.opportunity_id, h.opportunity_name, h.brand_id, h.brand_name, h.stage,
            h.proposed_value_inr, h.confirmed_value_inr, h.owner_id, h.owner_name, h.effective_at AS stage_effective_at,
            o.sponsor_campaign_id, o.originating_campaign_name, o.support_type, o.primary_contact_name, o.created_at
        FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY opportunity_id ORDER BY effective_at DESC, history_id DESC) rn
              FROM opp_history) h JOIN opportunities o USING (opportunity_id) WHERE h.rn = 1""",
    "qualification_current": """SELECT brand_id, brand_name, qualification_status, reason, source_campaign_name,
            sponsor_campaign_id, effective_at
        FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY brand_id ORDER BY effective_at DESC, history_id DESC) rn
              FROM qualification) WHERE rn = 1""",
    "interactions_clean": "SELECT DISTINCT * FROM interactions",
}


def ensure_task_schema(db_path=DB):
    """Tasks + suggestion state for the Actions workflow. Idempotent migration (adds missing columns,
    maps the legacy 'open' status to 'todo')."""
    con = db.connect(db_path)
    con.execute("""CREATE TABLE IF NOT EXISTS tasks (
        task_id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, owner_name TEXT, due_date TEXT,
        linked_entity TEXT, rationale TEXT, status TEXT DEFAULT 'todo',
        created_at TEXT DEFAULT (datetime('now','localtime')))""")
    have = set(db.table_columns(con, "tasks"))
    for col, decl in [("suggestion_key", "TEXT"), ("kind", "TEXT"), ("entity_ids", "TEXT"),
                      ("priority", "TEXT"), ("updated_at", "TEXT"), ("source", "TEXT")]:
        if col not in have:
            con.execute(f"ALTER TABLE tasks ADD COLUMN {col} {decl}")
    con.execute("UPDATE tasks SET status = 'todo' WHERE status = 'open' OR status IS NULL")
    con.execute("""CREATE TABLE IF NOT EXISTS suggestion_state (
        key TEXT PRIMARY KEY, state TEXT, until TEXT, reason TEXT, impact_at REAL,
        updated_at TEXT DEFAULT (datetime('now','localtime')))""")
    con.commit()
    con.close()


def _active_upload_frames(db_path):
    """Frames of the active uploaded dataset, or None to use the bundled original."""
    try:
        with db.connect(db_path) as con:
            if "active" not in db.table_columns(con, "datasets"):
                return None
            row = con.execute("SELECT name, content FROM datasets WHERE active = 1").fetchone()
    except Exception:
        return None
    if not row:
        return None
    import datasets
    return datasets.read_upload(row[0], row[1])


MANAGE_TABLES = ("campaign_settings", "user_campaigns", "campaign_events", "change_log", "collections")


def ensure_manage_schema(db_path=DB):
    """Campaign-management overlay. Source tables stay as the dataset defines them; app edits live here
    (and as appended opp_history versions). App-created campaigns are re-merged into `campaigns` after a reset."""
    con = db.connect(db_path)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS campaign_settings (
        sponsor_campaign_id TEXT PRIMARY KEY, owner_id TEXT, owner_name TEXT,
        planned_start_at TEXT, planned_end_at TEXT, goal_confirmed INTEGER, goal_qualified INTEGER,
        updated_at TEXT DEFAULT (datetime('now','localtime')));
    CREATE TABLE IF NOT EXISTS user_campaigns (
        sponsor_campaign_id TEXT PRIMARY KEY, campaign_name TEXT, channel TEXT, objective TEXT, audience TEXT,
        owner_name TEXT, owner_id TEXT, planned_start_at TEXT, planned_end_at TEXT, created_at TEXT);
    CREATE TABLE IF NOT EXISTS campaign_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id TEXT, type TEXT, decision TEXT, status TEXT,
        rationale TEXT, before_json TEXT, after_json TEXT, evidence_json TEXT, effective_date TEXT, actor TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime')));
    CREATE TABLE IF NOT EXISTS collections (
        id INTEGER PRIMARY KEY AUTOINCREMENT, opportunity_id TEXT, status TEXT, amount_inr INTEGER,
        event_date TEXT, due_date TEXT, note TEXT, source TEXT DEFAULT 'team', actor TEXT,
        created_at TEXT DEFAULT (datetime('now','localtime')));
    CREATE TABLE IF NOT EXISTS datasets (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, content BLOB, report_json TEXT, active INTEGER DEFAULT 0,
        uploaded_at TEXT DEFAULT (datetime('now','localtime')), applied_at TEXT);
    CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE IF NOT EXISTS change_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, field TEXT, old TEXT, new TEXT,
        note TEXT, ref TEXT, effective_date TEXT, actor TEXT, created_at TEXT DEFAULT (datetime('now','localtime')));
    """)
    cols = db.table_columns(con, "campaigns")
    missing = cols and con.execute("SELECT COUNT(*) FROM user_campaigns WHERE sponsor_campaign_id NOT IN "
                                   "(SELECT sponsor_campaign_id FROM campaigns)").fetchone()[0]
    if missing:  # merge app-created campaigns back after the source table was replaced (skip no-op statements:
        # on Postgres even a zero-row INSERT fires the statement trigger and would look like a data change)
        con.execute("INSERT INTO campaigns (campaign_name, channel, objective, audience, owner_name, planned_start_at, "
                    "planned_end_at, created_at, sponsor_campaign_id, owner_id) SELECT campaign_name, channel, objective, "
                    "audience, owner_name, planned_start_at, planned_end_at, created_at, sponsor_campaign_id, owner_id "
                    "FROM user_campaigns WHERE sponsor_campaign_id NOT IN (SELECT sponsor_campaign_id FROM campaigns)")
    if cols:
        create_campaigns_effective(con)
    con.commit()
    con.close()


def ensure_budgets(db_path=DB):
    """Seed SIMULATED campaign budgets (data/assumptions.json). Insert-if-missing so edits made in the
    management tool survive a data reset."""
    import json
    spec = json.loads((ROOT / "data" / "assumptions.json").read_text())
    con = db.connect(db_path)
    con.execute("""CREATE TABLE IF NOT EXISTS campaign_budgets (
        sponsor_campaign_id TEXT PRIMARY KEY, budget_inr INTEGER, planned_spend_inr INTEGER,
        basis TEXT, is_assumption INTEGER DEFAULT 1, updated_at TEXT DEFAULT (datetime('now','localtime')))""")
    for b in spec["campaign_budgets"]:
        con.execute("INSERT OR IGNORE INTO campaign_budgets (sponsor_campaign_id, budget_inr, planned_spend_inr, basis) "
                    "VALUES (?,?,?,?)", (b["sponsor_campaign_id"], b["budget_inr"], b["planned_spend_inr"], b["basis"]))
    con.commit()
    con.close()


CAMPAIGNS_EFFECTIVE = """SELECT c.campaign_name, c.channel, c.objective, c.audience,
       COALESCE(s.owner_name, c.owner_name) AS owner_name,
       COALESCE(s.planned_start_at, c.planned_start_at) AS planned_start_at,
       COALESCE(s.planned_end_at, c.planned_end_at) AS planned_end_at,
       c.created_at, c.sponsor_campaign_id, COALESCE(s.owner_id, c.owner_id) AS owner_id,
       s.goal_confirmed, s.goal_qualified,
       CASE WHEN u.sponsor_campaign_id IS NULL THEN 0 ELSE 1 END AS is_user_created
FROM campaigns c LEFT JOIN campaign_settings s USING (sponsor_campaign_id)
                 LEFT JOIN user_campaigns u USING (sponsor_campaign_id)"""


def create_campaigns_effective(con):
    con.execute("DROP VIEW IF EXISTS campaigns_effective")
    con.execute(f"CREATE VIEW campaigns_effective AS {CAMPAIGNS_EFFECTIVE}")


def create_views(con):
    """All views, on any connection (the DB itself, or the read mirror)."""
    for name, sql in VIEWS.items():
        con.execute(f"DROP VIEW IF EXISTS {name}")
        con.execute(f"CREATE VIEW {name} AS {sql}")


def ensure_views(db_path=DB):
    con = db.connect(db_path)
    create_views(con)
    con.commit()
    con.close()


def ingest(db_path=DB, xlsx=XLSX, verbose=True, frames=None):
    """Load the dataset into the DB. `frames` (sheet name -> DataFrame) overrides reading `xlsx` (used for uploads).
    With neither given explicitly, the ACTIVE dataset (an applied upload, else the bundled original) is used."""
    if not db.IS_PG:
        db_path.parent.mkdir(exist_ok=True)
    if frames is None and xlsx == XLSX:
        frames = _active_upload_frames(db_path)
    con = db.connect(db_path)
    report = []
    for sheet, (table, id_col) in SHEETS.items():
        df = (frames[sheet].copy() if frames is not None else pd.read_excel(xlsx, sheet_name=sheet)).dropna(how="all")
        raw = len(df)
        for c in df.columns:
            if c.endswith(DATE_HINTS):
                df[c] = df[c].map(to_ts)
        df = df.drop_duplicates()  # exact import retries
        if id_col:
            df = df.drop_duplicates(subset=[id_col], keep="last")
        db.write_frame(con, table, df)
        report.append((table, raw, len(df)))
    con.commit()
    con.close()
    ensure_views(db_path)
    ensure_budgets(db_path)
    ensure_task_schema(db_path)
    ensure_manage_schema(db_path)
    with db.connect(db_path) as con:  # Postgres: (re)attach the data-version triggers to the fresh tables
        db.ensure_version_triggers(con)
    if db.IS_PG:  # tables were recreated: let the next ensure_tables re-run its setup (chat tables, RLS)
        with db.connect(db_path) as con:
            con.execute("DELETE FROM data_meta WHERE key = 'schema'")
    if verbose:
        for t, r, d in report:
            print(f"{t:15s} raw={r:4d} deduped={d:4d} removed={r - d}")
    return report


if __name__ == "__main__":
    ingest()
