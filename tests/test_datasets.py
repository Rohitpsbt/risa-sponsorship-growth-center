"""Changed-dataset upload: validation, dry run, switch, reset and restore (temp DB)."""
import io
import shutil
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "server"))
import metrics as m  # noqa: E402

RAW = (ROOT / "Sponsor Dataset.xlsx").read_bytes()


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    db = tmp_path / "d.db"
    shutil.copy(m.DB, db)
    monkeypatch.setattr(m, "DB", db)
    import store
    store.ensure_tables()
    with store.con() as c:
        c.execute("DELETE FROM datasets")


def workbook(mutate):
    book = pd.read_excel(io.BytesIO(RAW), sheet_name=None)
    mutate(book)
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for k, v in book.items():
            v.to_excel(w, sheet_name=k, index=False)
    return buf.getvalue()


def add_confirmation(book):
    oh = book["Opportunity history"].dropna(how="all")
    row = oh[oh.stage == "negotiating"].iloc[0].copy()
    row.update({"stage": "partner_confirmed", "history_id": "OHNEW1", "effective_at": 45755.5, "confirmed_value_inr": 99000})
    book["Opportunity history"] = pd.concat([oh, pd.DataFrame([row])])


def test_original_validates_and_changed_applies():
    import datasets as ds
    assert ds.stage_upload("Sponsor Dataset.xlsx", RAW)["ok"]
    before = m.funnel()["confirmed_partnerships"]
    r = ds.stage_upload("changed.xlsx", workbook(add_confirmation))
    assert r["ok"] and m.funnel()["confirmed_partnerships"] == before  # staging changes nothing
    ds.apply_upload(r["dataset_id"])
    assert m.funnel()["confirmed_partnerships"] == before + 1
    assert ds.active()["name"] == "changed.xlsx"


def test_validation_errors_block_apply():
    import datasets as ds

    def bad(book):
        book["Opportunity history"].loc[0, "stage"] = "won"
        book["Sponsor interactions"] = book["Sponsor interactions"].drop(columns=["attempt_id"])
        del book["Targets"]
    r = ds.stage_upload("bad.xlsx", workbook(bad))
    text = " ".join(r["errors"])
    assert not r["ok"] and "won" in text and "attempt_id" in text and "Targets" in text
    with pytest.raises(ds.DatasetError):
        ds.apply_upload(r["dataset_id"])
    with pytest.raises(ds.DatasetError):
        ds.read_upload("data.pdf", b"x")


def test_zip_of_csvs_and_reset_keeps_upload_then_restore():
    import datasets as ds
    import manage as mg
    book = pd.read_excel(io.BytesIO(RAW), sheet_name=None)
    add_confirmation(book)
    z = io.BytesIO()
    with zipfile.ZipFile(z, "w") as zz:
        for csv, sheet in ds.CSV_TO_SHEET.items():
            zz.writestr(f"pack/{csv}", book[sheet].to_csv(index=False))
    r = ds.stage_upload("pack.zip", z.getvalue())
    assert r["ok"], r["errors"]
    ds.apply_upload(r["dataset_id"])
    after = m.funnel()["confirmed_partnerships"]
    mg.reset(full=False)  # "reset deal edits" re-ingests the ACTIVE (uploaded) dataset
    assert m.funnel()["confirmed_partnerships"] == after
    ds.restore_original()
    assert m.funnel()["confirmed_partnerships"] == after - 1 and ds.active()["original"]


def test_apply_can_clear_management():
    import datasets as ds
    import manage as mg
    mg.update_campaign("SC02", "2025-03-15", goal_confirmed=9)
    r = ds.stage_upload("changed.xlsx", workbook(add_confirmation))
    ds.apply_upload(r["dataset_id"], keep_management=False)
    assert m._q("SELECT COUNT(*) n FROM campaign_settings").n[0] == 0
