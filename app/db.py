"""Portable database layer: SQLite (default: local work and tests) or PostgreSQL (DB_BACKEND=postgres, e.g. Supabase).

The rest of the code keeps writing SQLite-flavoured SQL with `?` placeholders; for Postgres this module translates the
few dialect differences we use (placeholders, datetime('now'), INSERT OR IGNORE/REPLACE, scalar MIN/MAX, AUTOINCREMENT,
BLOB, LIKE, IS NOT 'x') and returns rows that behave like sqlite3.Row (by name and by index).

Postgres is only used when DB_BACKEND=postgres is set explicitly, so a DATABASE_URL in .env can never point the test
suite at live data.
"""
import os
import re
import sqlite3
import tempfile
import threading
import time
import uuid
from decimal import Decimal
from pathlib import Path

import pandas as pd

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # pragma: no cover
    pass

BACKEND = "postgres" if os.getenv("DB_BACKEND", "").lower() in ("postgres", "postgresql") else "sqlite"
IS_PG = BACKEND == "postgres"
NOW_PG = "to_char(now() AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM-DD HH24:MI:SS')"

# tables whose integer primary key is generated: INSERTs get RETURNING so lastrowid works on Postgres
SERIAL_PK = {"tasks": "task_id", "messages": "id", "collections": "id", "campaign_events": "id",
             "change_log": "id", "feedback": "id", "datasets": "id"}
UPSERT_PK = {"app_settings": "key", "suggestion_state": "key", "campaign_budgets": "sponsor_campaign_id", "campaign_settings": "sponsor_campaign_id"}
SOURCE_TABLES = ["event", "targets", "brands", "contacts", "campaigns", "interactions", "qualification",
                 "opportunities", "opp_history", "activations"]

_pool = None


def _pg_pool():
    global _pool
    if _pool is None:
        from psycopg_pool import ConnectionPool
        url = os.environ["DATABASE_URL"]
        # Supabase transaction pooler: no server-side prepared statements
        _pool = ConnectionPool(url, min_size=1, max_size=int(os.getenv("DB_POOL_MAX", "5")), open=True,
                               kwargs={"prepare_threshold": None, "autocommit": False, "connect_timeout": 10})
    return _pool


# ------------------------------------------------------------------ SQL translation (SQLite -> Postgres)
def _scalar_minmax(sql):
    """SQLite two-argument MIN(a, b) / MAX(a, b) -> LEAST / GREATEST (aggregate one-arg forms untouched)."""
    out, i = [], 0
    pat = re.compile(r"\b(MIN|MAX)\(", re.I)
    while True:
        mt = pat.search(sql, i)
        if not mt:
            out.append(sql[i:])
            return "".join(out)
        depth, j, comma = 1, mt.end(), False
        while j < len(sql) and depth:
            ch = sql[j]
            depth += ch == "("
            depth -= ch == ")"
            comma |= ch == "," and depth == 1
            j += 1
        name = mt.group(1).upper()
        out.append(sql[i:mt.start()] + (("LEAST(" if name == "MIN" else "GREATEST(") if comma else mt.group(0)))
        i = mt.end()


def translate(sql, has_params):
    s = sql
    s = re.sub(r"datetime\('now'\s*,\s*'localtime'\)", NOW_PG, s, flags=re.I)
    s = re.sub(r"INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY", s, flags=re.I)
    s = re.sub(r"\bBLOB\b", "BYTEA", s)
    s = re.sub(r"\bIS NOT '", "IS DISTINCT FROM '", s)
    s = re.sub(r"(?<![I\w])LIKE\b", "ILIKE", s)
    s = _scalar_minmax(s)
    m = re.match(r"\s*INSERT\s+OR\s+IGNORE\s+INTO\s+(\w+)", s, re.I)
    if m:
        s = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, count=1, flags=re.I).rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    m = re.match(r"\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*\(([^)]*)\)", s, re.I)
    if m:
        table, cols = m.group(1), [c.strip() for c in m.group(2).split(",")]
        pk = UPSERT_PK[table]
        sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != pk)
        s = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", s, count=1, flags=re.I).rstrip().rstrip(";")
        s += f" ON CONFLICT ({pk}) DO UPDATE SET {sets}"
    m = re.match(r"\s*INSERT\s+INTO\s+(\w+)", s, re.I)
    if m and m.group(1) in SERIAL_PK and "RETURNING" not in s.upper() and "ON CONFLICT DO NOTHING" not in s.upper():
        s = s.rstrip().rstrip(";") + f" RETURNING {SERIAL_PK[m.group(1)]}"
    if has_params:
        s = s.replace("%", "%%").replace("?", "%s")
    return s


# ------------------------------------------------------------------ rows / cursors / connections
class Row(dict):
    """dict that also supports positional access, like sqlite3.Row."""
    def __init__(self, cols, vals):
        super().__init__(zip(cols, (_py(v) for v in vals)))
        self._vals = [_py(v) for v in vals]

    def __getitem__(self, k):
        return self._vals[k] if isinstance(k, int) else super().__getitem__(k)


def _py(v):
    return int(v) if isinstance(v, Decimal) and v == int(v) else float(v) if isinstance(v, Decimal) else \
        bytes(v) if isinstance(v, memoryview) else v


class PgCursor:
    def __init__(self, cur, returning):
        self._cur, self.rowcount = cur, cur.rowcount
        self.description = cur.description
        self.lastrowid = None
        if returning and cur.description:
            row = cur.fetchone()
            self.lastrowid = row[0] if row else None
            self._rows = []
        else:
            self._rows = None

    def _cols(self):
        return [d.name for d in self.description] if self.description else []

    def fetchone(self):
        if self._rows is not None or not self.description:
            return None
        r = self._cur.fetchone()
        return Row(self._cols(), r) if r is not None else None

    def fetchall(self):
        if self._rows is not None or not self.description:
            return []
        cols = self._cols()
        return [Row(cols, r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())


class PgConn:
    def __init__(self, readonly=False):
        self._pool = _pg_pool()
        self._c = self._pool.getconn()
        self._wrote = False
        schema = os.getenv("DB_SCHEMA")
        if schema:  # isolated schema (tests / smoke runs); LOCAL keeps it to this transaction, safe with poolers
            if not re.fullmatch(r"[a-z_][a-z0-9_]*", schema):
                raise ValueError("DB_SCHEMA must be a simple lowercase identifier")
            self._c.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
            self._c.execute(f"SET LOCAL search_path TO {schema}")
        if readonly:
            self._c.execute("SET TRANSACTION READ ONLY")
            self._c.execute("SET LOCAL statement_timeout = '5s'")

    def execute(self, sql, params=()):
        params = tuple(params or ())
        s = translate(sql, bool(params))
        if not re.match(r"\s*(SELECT|WITH|SET|SHOW)\b", s, re.I) and not re.search(r"\b(result_cache|data_meta)\b", s):
            self._wrote = True  # (cache / bookkeeping writes don't change data, so they don't stale the mirror)
        cur = self._c.cursor()
        cur.execute(s, params if params else None)
        return PgCursor(cur, returning=" RETURNING " in s.upper())

    def executescript(self, script):
        self._wrote = True
        self._c.execute(translate(script, False))

    def commit(self):
        self._c.commit()
        if self._wrote:
            mark_mirror_dirty()

    def rollback(self):
        self._c.rollback()

    def close(self):
        if self._c is not None:
            self._pool.putconn(self._c)
            self._c = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        try:
            (self._c.rollback if exc_type else self._c.commit)()
            if self._wrote and not exc_type:
                mark_mirror_dirty()
        finally:
            self.close()
        return False


class SqliteConn:
    """Thin wrapper so `with connect() as c:` commits AND closes on both backends."""
    def __init__(self, path, readonly=False):
        self._c = sqlite3.connect(f"file:{path}?mode=ro", uri=True) if readonly else sqlite3.connect(path)
        self._c.row_factory = sqlite3.Row

    def execute(self, sql, params=()):
        return self._c.execute(sql, params)

    def executescript(self, s):
        return self._c.executescript(s)

    def commit(self):
        self._c.commit()

    def rollback(self):
        self._c.rollback()

    def close(self):
        self._c.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        try:
            (self._c.rollback if exc_type else self._c.commit)()
        finally:
            self._c.close()
        return False


def connect(path=None, readonly=False):
    if IS_PG:
        return PgConn(readonly)
    import metrics as m
    return SqliteConn(path or m.DB, readonly)


Error = (sqlite3.Error, Exception)


# ------------------------------------------------------------------ helpers
def query_df(sql, params=(), path=None, readonly=False):
    """Analytics reads. On Postgres these run against the local read mirror (SQLite dialect, read-only)."""
    with (SqliteConn(mirror_path(), readonly=True) if IS_PG else connect(path, readonly)) as c:
        cur = c.execute(sql, params)
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description] if cur.description else []
    return pd.DataFrame([tuple(r) for r in rows], columns=cols)


# ------------------------------------------------------------------ read mirror (Postgres only)
# Analytics issue hundreds of small reads per page. Over a network that is slow, so on Postgres every read
# goes to a local SQLite snapshot of the database, rebuilt only when the 'all' version counter (bumped by
# triggers on every table) changes. Writes always go to Postgres and mark the mirror dirty immediately;
# writes from other server instances are picked up within MIRROR_TTL seconds.
MIRROR_TTL = float(os.getenv("MIRROR_TTL", "1.0"))
MIRROR_SKIP = {"datasets", "conversations", "messages", "feedback", "data_meta", "result_cache"}
_mirror = {"path": None, "version": None, "checked": 0.0, "dirty": True}
_mirror_lock = threading.Lock()


def mark_mirror_dirty():
    _mirror["dirty"] = True


def _versions(c):
    rows = {r[0]: r[1] for r in c.execute("SELECT key, value FROM data_meta").fetchall()}
    return rows.get("version", 0), rows.get("all", 0)


def mirror_path():
    now = time.time()
    if _mirror["path"] and not _mirror["dirty"] and now - _mirror["checked"] < MIRROR_TTL:
        return _mirror["path"]
    with _mirror_lock:
        with connect() as c:
            _, v_all = _versions(c)
            _mirror["checked"] = time.time()
            if _mirror["path"] and v_all == _mirror["version"] and not _mirror["dirty"]:
                return _mirror["path"]
            _mirror["dirty"] = False  # cleared before loading: a write during the load re-dirties it
            tables = [r[0] for r in c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = "
                                              "current_schema() AND table_type = 'BASE TABLE'").fetchall()]
            frames = {}
            for t in tables:
                if t in MIRROR_SKIP:
                    continue
                cur = c.execute(f"SELECT * FROM {t}")
                frames[t] = pd.DataFrame([list(r._vals) for r in cur.fetchall()],
                                         columns=[d.name for d in cur.description])
        path = os.path.join(tempfile.gettempdir(), f"risa_mirror_{uuid.uuid4().hex[:8]}.db")
        lite = sqlite3.connect(path)
        for t, df in frames.items():
            df.to_sql(t, lite, index=False)
        from ingest import create_campaigns_effective, create_views
        create_views(lite)
        if "campaigns" in frames:
            create_campaigns_effective(lite)
        lite.commit()
        lite.close()
        old, _mirror["path"], _mirror["version"] = _mirror["path"], path, v_all
        if old and os.path.exists(old):
            try:
                os.remove(old)
            except OSError:
                pass
        return path


def table_columns(con, table):
    if IS_PG:
        return [r[0] for r in con.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = "
                                          "current_schema() AND table_name = ? ORDER BY ordinal_position", (table,)).fetchall()]
    return [r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()]


def table_exists(table, path=None):
    try:
        with connect(path) as c:
            return bool(table_columns(c, table))
    except Exception:
        return False


def write_frame(con, table, df):
    """Replace `table` with the DataFrame (both backends). Columns: int -> BIGINT, float -> DOUBLE, else TEXT."""
    if not IS_PG:
        df.to_sql(table, con._c, if_exists="replace", index=False)
        return
    def typ(s):
        return "BIGINT" if pd.api.types.is_integer_dtype(s) or pd.api.types.is_bool_dtype(s) else \
            "DOUBLE PRECISION" if pd.api.types.is_float_dtype(s) else "TEXT"
    con.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    con.execute(f"CREATE TABLE {table} (" + ", ".join(f'"{c}" {typ(df[c])}' for c in df.columns) + ")")
    cols = ", ".join(f'"{c}"' for c in df.columns)
    clean = df.astype(object).where(df.notna(), None)
    with con._c.cursor().copy(f"COPY {table} ({cols}) FROM STDIN") as cp:
        for row in clean.itertuples(index=False):
            cp.write_row([int(v) if isinstance(v, bool) else v for v in row])


# ------------------------------------------------------------------ data version (Postgres: trigger-maintained counter)
def ensure_version_triggers(con, bump=True):
    """Any INSERT/UPDATE/DELETE/TRUNCATE on a source table bumps data_meta.version (even edits made in the
    Supabase table editor), so caches and 'data changed' banners stay correct without file mtimes."""
    if not IS_PG:
        return
    con.execute("CREATE TABLE IF NOT EXISTS data_meta (key TEXT PRIMARY KEY, value BIGINT)")
    con.execute("INSERT INTO data_meta (key, value) VALUES ('version', 1), ('all', 1) ON CONFLICT DO NOTHING")
    # 'version' = sponsorship SOURCE data (drives "data changed" banners); 'all' = any table (drives the read mirror)
    con.execute("""CREATE OR REPLACE FUNCTION bump_data_version() RETURNS trigger AS $$
        BEGIN
          UPDATE data_meta SET value = value + 1 WHERE key = 'all' OR (key = 'version' AND TG_ARGV[0] = 'source');
          RETURN NULL;
        END $$ LANGUAGE plpgsql""")
    tables = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = "
                                        "current_schema() AND table_type = 'BASE TABLE'").fetchall()]
    for t in tables:
        if t in ("data_meta", "result_cache"):
            continue
        kind = "source" if t in SOURCE_TABLES else "app"
        con.execute(f"DROP TRIGGER IF EXISTS bump_version ON {t}")
        con.execute(f"CREATE TRIGGER bump_version AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON {t} "
                    f"FOR EACH STATEMENT EXECUTE FUNCTION bump_data_version('{kind}')")
    # Lock the tables away from Supabase's auto-generated Data API: RLS on with no policies denies the anon /
    # authenticated roles, while this backend (connecting as the table owner) is unaffected.
    for t in tables:
        con.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    if bump:  # only after a real data load; startup re-attachment must not look like a data change
        con.execute("UPDATE data_meta SET value = value + 1")


def pg_data_version():
    with connect() as c:
        r = c.execute("SELECT value FROM data_meta WHERE key = 'version'").fetchone()
    return f"pg{r[0] if r else 0}"
