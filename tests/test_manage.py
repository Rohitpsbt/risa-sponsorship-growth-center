"""Campaign & deal management: writes, validation, history, undo, decisions, resets (temp DB, no LLM)."""
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "server"))
import analytics as A  # noqa: E402
import manage as mg  # noqa: E402
import metrics as m  # noqa: E402

D = "2025-03-15"


@pytest.fixture(autouse=True)
def tmp_db(tmp_path, monkeypatch):
    db = tmp_path / "m.db"
    shutil.copy(m.DB, db)
    monkeypatch.setattr(m, "DB", db)
    monkeypatch.setattr(A, "save_thresholds", lambda t: None)  # never touch the real thresholds file
    import store
    store.ensure_tables()
    with sqlite3.connect(db) as c:
        for t in ("tasks", "campaign_events", "change_log", "campaign_settings", "user_campaigns", "suggestion_state"):
            c.execute(f"DELETE FROM {t}")
    yield db


def open_deal(stage="negotiating"):
    return next(o for o in m.pipeline(D)["opportunities"] if o["stage"] == stage)


def changes():
    return mg.recent_changes(limit=100)


def test_move_appends_version_and_updates_analytics():
    o = open_deal()
    before = m.funnel(D)["confirmed_partnerships"]
    n_versions = len(m._q("SELECT * FROM opp_history WHERE opportunity_id=?", (o["opportunity_id"],)))
    r = mg.move_deal(o["opportunity_id"], "partner_confirmed", D, confirmed_value=99000, actor="Riya Kapoor")
    assert r["from"] == "negotiating" and r["to"] == "partner_confirmed"
    assert len(m._q("SELECT * FROM opp_history WHERE opportunity_id=?", (o["opportunity_id"],))) == n_versions + 1
    assert m.funnel(D)["confirmed_partnerships"] == before + 1
    assert m.funnel("2025-03-14")["confirmed_partnerships"] == m.funnel("2025-03-14")["confirmed_partnerships"]
    assert A.today(D)["kpis"]["confirmed"]["actual"] == before + 1
    assert changes()[0]["field"] == "stage" and changes()[0]["actor"] == "Riya Kapoor"


def test_backdating_and_validation_rejected():
    o = open_deal()
    with pytest.raises(mg.ManageError, match="or later"):
        mg.move_deal(o["opportunity_id"], "partner_confirmed", "2025-01-16")
    with pytest.raises(mg.ManageError, match="reason"):
        mg.move_deal(o["opportunity_id"], "lost", D)
    with pytest.raises(mg.ManageError):
        mg.move_deal(o["opportunity_id"], "won", D)
    with pytest.raises(mg.ManageError, match="data period"):
        mg.move_deal(o["opportunity_id"], "contacted", "2026-01-01")


def test_undo_restores_previous_state():
    o = open_deal()
    mg.move_deal(o["opportunity_id"], "contacted", D)
    assert next(x for x in m.pipeline(D)["opportunities"] if x["opportunity_id"] == o["opportunity_id"])["stage"] == "contacted"
    mg.undo_deal(o["opportunity_id"])
    assert next(x for x in m.pipeline(D)["opportunities"] if x["opportunity_id"] == o["opportunity_id"])["stage"] == "negotiating"
    with pytest.raises(mg.ManageError):
        mg.undo_deal(o["opportunity_id"])  # nothing left to undo


def test_stop_decision_sets_status_halts_spend_and_silences_suggestions():
    cid = "SC01"
    spend_before = next(b for b in A.budget_summary("2025-04-10")["campaigns"] if b["campaign_id"] == cid)["spent_to_date_inr"]
    r = mg.record_decision(cid, "stop", "Proposals never convert", D, actor="Kabir Shah")
    assert "status set to stopped" in r["effects"] and r["review_task_id"]
    h = next(x for x in A.campaign_health("2025-03-20")["campaigns"] if x["campaign_id"] == cid)
    assert h["flag"] == "stopped" and h["rule_flag"] in ("scale", "change", "stop")
    assert next(x for x in A.campaign_health("2025-03-10")["campaigns"] if x["campaign_id"] == cid)["flag"] != "stopped"  # time-aware
    spend_after = next(b for b in A.budget_summary("2025-04-10")["campaigns"] if b["campaign_id"] == cid)["spent_to_date_inr"]
    assert spend_after < spend_before
    keys = [s["key"] for s in A.alerts("2025-03-20")["alerts"]]
    assert f"campaign_review:{cid}" not in keys and f"campaign_stop:{cid}" not in keys


def test_decision_snapshot_and_outcome():
    cid = "SC03"
    r = mg.record_decision(cid, "scale", "Best positive rate", D, new_budget=30000, review_task=False)
    ev = mg.campaign_events(cid)
    dec = next(e for e in ev if e["id"] == r["event_id"])
    assert dec["evidence"]["confirmed"] == next(c for c in m.campaign_performance(D)["campaigns"] if c["campaign_id"] == cid)["confirmed"]
    assert any(e["type"] == "budget" for e in ev)
    # The source data itself changes after 15 Mar (a LinkedIn partnership is later withdrawn), so compare
    # the outcome with and without our extra confirmation rather than assuming a fixed number.
    baseline = A.decision_outcome(dec, "2025-03-25")["deltas"]["confirmed"]
    deal = next(o for o in m.pipeline(D)["opportunities"] if o["originating_campaign"] == "Brand Leader LinkedIn" and o["stage"] == "negotiating")
    mg.move_deal(deal["opportunity_id"], "partner_confirmed", "2025-03-20", confirmed_value=50000)
    out = A.decision_outcome(dec, "2025-03-25")
    assert out["deltas"]["confirmed"] == baseline + 1 and "days since" in out["summary"]
    assert any(s["kind"] == "decision_review" for s in A.alerts("2025-03-30")["alerts"])  # 14+ days later


def test_campaign_edits_and_new_campaign():
    mg.update_campaign("SC02", D, owner_name="Meera Iyer", goal_confirmed=10, budget_inr=12000)
    row = next(c for c in A.campaign_list(D)["campaigns"] if c["campaign_id"] == "SC02")
    assert row["owner"] == "Meera Iyer" and row["goal"]["confirmed"] == 10 and row["budget"]["budget_inr"] == 12000
    with pytest.raises(mg.ManageError, match="end date"):
        mg.update_campaign("SC02", D, planned_start_at="2025-04-01", planned_end_at="2025-03-01")
    r = mg.create_campaign("Alumni Founders Breakfast", "event", "Riya Kapoor", "2025-03-16", "2025-04-05", D, budget_inr=8000)
    assert any(c["campaign_id"] == r["campaign_id"] for c in A.campaign_list(D)["campaigns"])
    assert any(c["campaign_id"] == r["campaign_id"] for c in m.campaign_performance(D)["campaigns"])


def test_new_deal_flows_into_pipeline():
    before = m.funnel(D)["opportunities_total"]
    brand = m._q("SELECT brand_id FROM brands LIMIT 1").iloc[0].brand_id
    r = mg.create_deal(brand, "SC02", 60000, D)
    assert m.funnel(D)["opportunities_total"] == before + 1
    assert any(i["type"] == "stage" for i in mg.deal_timeline(r["opportunity_id"])["items"])


def test_reset_keeps_management_unless_full():
    from ingest import ingest  # noqa: F401
    mg.create_campaign("Kept Campaign", "email", "Kabir Shah", "2025-03-16", "2025-04-05", D)
    mg.move_deal(open_deal()["opportunity_id"], "contacted", D)
    mg.reset(full=False)
    assert m._q("SELECT COUNT(*) n FROM opp_history WHERE history_id LIKE 'OHUI%'").n[0] == 0
    assert m._q("SELECT COUNT(*) n FROM campaigns WHERE campaign_name='Kept Campaign'").n[0] == 1
    mg.reset(full=True)
    assert m._q("SELECT COUNT(*) n FROM campaigns WHERE campaign_name='Kept Campaign'").n[0] == 0


def test_every_write_is_logged():
    o = open_deal()
    mg.move_deal(o["opportunity_id"], "contacted", D)
    mg.update_deal(o["opportunity_id"], D, proposed_value=12345)
    mg.update_campaign("SC04", D, status="paused", rationale="testing")
    fields = [c["field"] for c in changes()]
    assert {"stage", "proposed_value_inr", "status"} <= set(fields)


def test_collections_validation_and_cash_metrics():
    conf = m.latest_opportunities(D)
    oid = conf[conf.stage == "partner_confirmed"].iloc[0].opportunity_id
    value = int(conf[conf.opportunity_id == oid].iloc[0].confirmed_value_inr)
    assert A.cash_summary(D)["tracking"] is False
    with pytest.raises(mg.ManageError, match="confirmed"):
        mg.record_collection(open_deal()["opportunity_id"], "po_raised", D)
    with pytest.raises(mg.ManageError, match="more than the confirmed"):
        mg.record_collection(oid, "paid", D, value + 1)
    mg.record_collection(oid, "po_raised", D)
    with pytest.raises(mg.ManageError, match="already"):
        mg.record_collection(oid, "po_raised", D)
    mg.record_collection(oid, "invoiced", D, value, "2025-03-20")
    mg.record_collection(oid, "paid", D, value // 2)
    c = A.cash_summary(D)
    row = next(x for x in c["deals"] if x["opportunity_id"] == oid)
    assert c["tracking"] and row["state"] == "part_paid" and c["collected_inr"] == value // 2
    assert next(x for x in A.cash_summary("2025-03-25")["deals"] if x["opportunity_id"] == oid)["overdue"]
    assert any(s["kind"] == "payment_overdue" for s in A.alerts("2025-03-25")["alerts"])
    assert A.cash_summary("2025-03-10")["collected_inr"] == 0  # time-aware: nothing before the event date


def test_no_po_suggestion_resolves_and_sample_roundtrip():
    r = mg.load_sample_collections()
    assert r["events"] > 0 and A.cash_summary("2025-04-20")["simulated"]
    sug = next((s for s in A.alerts("2025-03-15")["alerts"] if s["kind"] == "no_po"), None)
    if sug:  # resolve it by recording POs, evidence must flip
        for oid in sug["entity_ids"]:
            try:
                mg.record_collection(oid, "po_raised", "2025-03-15")
            except mg.ManageError:
                pass
        assert A.task_evidence({"kind": "no_po", "entity_ids": sug["entity_ids"]}, "2025-03-15")["state"] == "resolved"
    mg.clear_sample_collections()
    assert m._q("SELECT COUNT(*) n FROM collections WHERE source='simulated'").n[0] == 0


def test_demo_workspace_fills_and_removes_cleanly():
    mg.remove_demo_workspace()  # the copied DB may already have it loaded: start from the clean state
    budget0 = m._q("SELECT budget_inr FROM campaign_budgets WHERE sponsor_campaign_id='SC05'").budget_inr[0]
    r = mg.load_demo_workspace()
    assert r["loaded"] and r["tasks"] >= 10 and r["decisions"] >= 3
    tasks = m.list_tasks()["tasks"]
    by = {s: sum(1 for t in tasks if t["status"] == s) for s in ("todo", "in_progress", "done")}
    assert all(n >= 2 for n in by.values()), by
    assert any(t["kind"] == "stalled" and t["entity_ids"] for t in tasks)  # tied to real deals, evidence works
    camp = {c["campaign_id"]: c for c in A.campaign_list("2025-04-20")["campaigns"]}
    assert camp["SC02"]["goal"]["confirmed"] == 10
    assert any(e["type"] == "decision" and e["decision"] == "scale" for e in mg.campaign_events("SC05"))
    assert m._q("SELECT budget_inr FROM campaign_budgets WHERE sponsor_campaign_id='SC05'").budget_inr[0] == 18000
    # suggestions that already have a task are no longer offered again
    keys = [s["key"] for s in A.actions("2025-03-15")["suggestions"]]
    assert "pace" not in keys and "stalled:T05" not in keys
    mg.load_demo_workspace()  # idempotent: reloading does not duplicate
    assert len(m.list_tasks()["tasks"]) == len(tasks)
    mg.remove_demo_workspace()
    assert m.list_tasks()["tasks"] == [] and mg.campaign_events("SC05") == []
    assert m._q("SELECT budget_inr FROM campaign_budgets WHERE sponsor_campaign_id='SC05'").budget_inr[0] == budget0
    assert m._q("SELECT COUNT(*) n FROM campaign_settings").n[0] == 0 and not mg.demo_workspace_status()["loaded"]
