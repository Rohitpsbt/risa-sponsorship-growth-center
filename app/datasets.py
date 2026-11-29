"""Upload a changed dataset (xlsx like the provided workbook, or a zip of the CSVs), validate it against the
field guide, dry-run, then switch the app to it. The original workbook stays bundled for "restore original".
Uploaded files are stored in the DB (works on read-only serverless filesystems too)."""
import io
import json
import sqlite3
import zipfile

import pandas as pd

import metrics as m
from ingest import DATE_HINTS, SHEETS, XLSX, ensure_manage_schema, ingest, to_ts

CSV_TO_SHEET = {
    "event.csv": "Event", "targets.csv": "Targets", "brands.csv": "Brands", "contacts.csv": "Sponsor contacts",
    "sponsor_campaigns.csv": "Sponsor campaigns", "sponsor_interactions.csv": "Sponsor interactions",
    "brand_qualification_history.csv": "Brand qualification", "opportunities.csv": "Partner opportunities",
    "opportunity_history.csv": "Opportunity history", "sponsor_activations.csv": "Sponsor activations",
}
ENUMS = {
    ("Sponsor interactions", "event_type"): {"outreach_sent", "delivered", "replied", "meeting_booked", "meeting_held",
                                             "opt_out", "introduction_received", "web_inbound"},
    ("Opportunity history", "stage"): set(m.STAGE_ORDER),
    ("Brand qualification", "qualification_status"): {"unreviewed", "engaged", "qualified", "unqualified", "dormant"},
    ("Partner opportunities", "support_type"): {"cash", "in_kind"},
}
REFS = [("Opportunity history", "opportunity_id", "Partner opportunities", "opportunity_id"),
        ("Sponsor interactions", "brand_id", "Brands", "brand_id"),
        ("Partner opportunities", "brand_id", "Brands", "brand_id"),
        ("Sponsor interactions", "sponsor_campaign_id", "Sponsor campaigns", "sponsor_campaign_id")]


class DatasetError(ValueError):
    pass


def _required_columns():
    """Columns per sheet from the bundled field guide (source of truth for the schema)."""
    fg = pd.read_excel(XLSX, sheet_name="Field guide").dropna(how="all")
    csv_names = {k.replace(".csv", ""): v for k, v in CSV_TO_SHEET.items()}
    alias = {"contacts": "Sponsor contacts", "event": "Event", "targets": "Targets", "brands": "Brands"}
    out = {}
    for _, r in fg.iterrows():
        sheet = csv_names.get(str(r.source_table).replace(".csv", "")) or alias.get(str(r.source_table).replace(".csv", ""))
        if sheet:
            out.setdefault(sheet, []).append(r.field)
    return out


def read_upload(name, content):
    """Return {sheet: DataFrame} from xlsx bytes or a zip of CSVs."""
    name = (name or "").lower()
    if name.endswith(".zip"):
        frames = {}
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            for f in z.namelist():
                base = f.rsplit("/", 1)[-1].lower()
                if base in CSV_TO_SHEET:
                    frames[CSV_TO_SHEET[base]] = pd.read_csv(z.open(f))
        return frames
    if name.endswith((".xlsx", ".xlsm")):
        book = pd.read_excel(io.BytesIO(content), sheet_name=None)
        return {k: v for k, v in book.items() if k in SHEETS}
    raise DatasetError("Upload an .xlsx workbook like the provided dataset, or a .zip of its CSV files.")


def validate(frames):
    errors, warnings, tables = [], [], []
    req = _required_columns()
    for sheet, (table, id_col) in SHEETS.items():
        if sheet not in frames:
            errors.append(f"Missing sheet '{sheet}'.")
            continue
        df = frames[sheet].dropna(how="all")
        missing = [c for c in req.get(sheet, []) if c not in df.columns]
        if missing:
            errors.append(f"{sheet}: missing column(s) {', '.join(missing)}.")
            continue
        for c in df.columns:
            if c.endswith(DATE_HINTS):
                bad = []
                for i, v in df[c].items():
                    try:
                        if not (isinstance(v, float) and pd.isna(v)):
                            to_ts(v)
                    except Exception:
                        bad.append(i + 2)  # Excel row number (header is row 1)
                if bad:
                    errors.append(f"{sheet}.{c}: {len(bad)} unreadable date(s), e.g. row {bad[0]}.")
        for (sh, col), allowed in ENUMS.items():
            if sh == sheet and col in df.columns:
                odd = sorted(set(df[col].dropna().astype(str)) - allowed)
                if odd:
                    errors.append(f"{sheet}.{col}: unknown value(s) {', '.join(odd[:5])}.")
        exact = len(df) - len(df.drop_duplicates())
        conflicts = 0
        if id_col and id_col in df.columns:
            d = df.drop_duplicates()
            conflicts = int(d[id_col].duplicated().sum())
            if conflicts:
                warnings.append(f"{sheet}: {conflicts} ID(s) appear with different values; the last row is kept.")
        tables.append({"sheet": sheet, "rows": int(len(df)), "exact_duplicates_removed": int(exact), "conflicting_ids": conflicts})
    if not errors:
        if len(frames["Event"].dropna(how="all")) != 1:
            errors.append("Event: exactly one row is required.")
        if frames["Targets"].dropna(how="all").empty:
            errors.append("Targets: at least one target version is required.")
        for src, col, dst, key in REFS:
            orphan = set(frames[src][col].dropna().astype(str)) - set(frames[dst][key].dropna().astype(str))
            if orphan:
                warnings.append(f"{src}.{col}: {len(orphan)} value(s) not found in {dst} (e.g. {sorted(orphan)[0]}).")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "tables": tables}


def _con():
    c = sqlite3.connect(m.DB)
    c.row_factory = sqlite3.Row
    return c


def stage_upload(name, content):
    """Validate an upload and keep it (inactive) so it can be applied after the user reviews the report."""
    frames = read_upload(name, content)
    report = validate(frames)
    ensure_manage_schema(m.DB)
    with _con() as c:
        cur = c.execute("INSERT INTO datasets (name, content, report_json) VALUES (?,?,?)", (name, content, json.dumps(report)))
        return {"dataset_id": cur.lastrowid, "name": name, **report}


def apply_upload(dataset_id, keep_management=True):
    with _con() as c:
        row = c.execute("SELECT * FROM datasets WHERE id = ?", (dataset_id,)).fetchone()
    if not row:
        raise DatasetError("That upload no longer exists; upload the file again.")
    report = json.loads(row["report_json"])
    if not report["ok"]:
        raise DatasetError("This file has validation errors; fix them and upload again.")
    frames = read_upload(row["name"], row["content"])
    import manage as mg
    with _con() as c:
        if not keep_management:
            from ingest import MANAGE_TABLES
            for t in MANAGE_TABLES:
                c.execute(f"DELETE FROM {t}")
        c.execute("UPDATE datasets SET active = 0")
        c.execute("UPDATE datasets SET active = 1, applied_at = datetime('now','localtime') WHERE id = ?", (dataset_id,))
    ingest(db_path=m.DB, frames=frames, verbose=False)
    mg.record_change_standalone("dataset", str(dataset_id), "applied", None, row["name"])
    return {"ok": True, "active": active()}


def restore_original():
    with _con() as c:
        c.execute("UPDATE datasets SET active = 0")
    import manage as mg
    mg.reset(full=True)
    return {"ok": True, "active": active()}


def active():
    try:
        with _con() as c:
            row = c.execute("SELECT id, name, uploaded_at, applied_at, report_json FROM datasets WHERE active = 1").fetchone()
    except sqlite3.Error:
        row = None
    counts = {t: int(m._q(f"SELECT COUNT(*) n FROM {t}").n[0]) for t in ("brands", "interactions", "opportunities", "opp_history")}
    if not row:
        return {"name": "Original dataset (Sponsor Dataset.xlsx)", "original": True, "counts": counts}
    return {"id": row["id"], "name": row["name"], "original": False, "applied_at": row["applied_at"], "counts": counts,
            "warnings": json.loads(row["report_json"]).get("warnings", [])}
