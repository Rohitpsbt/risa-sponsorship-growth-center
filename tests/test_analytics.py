import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import analytics as A  # noqa: E402
import metrics as m  # noqa: E402


def test_weekly_series_matches_funnel():
    for pt in A.weekly_series("2025-04-20"):
        f = m.funnel(pt["as_of"])
        assert (pt["confirmed"], pt["qualified"]) == (f["confirmed_partnerships"], f["qualified_brands"])


def test_target_step_in_series():
    goals = {pt["as_of"]: pt["confirmed_goal"] for pt in A.weekly_series("2025-04-20")}
    assert goals["2025-03-10"] == 20 and goals["2025-03-17"] == 28


def test_funnels_keep_populations_separate():
    fs = A.funnel_steps("2025-04-20")
    assert fs["outreach"][0]["label"] == "Outreach attempts" and fs["deals"][0]["label"] == "Deal created"
    assert fs["deals"][0]["count"] == 58
    assert sum(1 for s in fs["outreach"] if s.get("bottleneck")) == 1


def test_projection_ignores_future(tmp_path, monkeypatch):
    """Projection on 15 Mar must be identical whether or not post-15-Mar rows exist in the DB."""
    db = tmp_path / "trunc.db"
    shutil.copy(m.DB, db)
    with sqlite3.connect(db) as c:
        c.execute("DELETE FROM opp_history WHERE effective_at > '2025-03-15 23:59:59'")
        c.execute("DELETE FROM interactions WHERE occurred_at > '2025-03-15 23:59:59'")
        c.execute("DELETE FROM qualification WHERE effective_at > '2025-03-15 23:59:59'")
    full = A.projection_point("2025-03-15")
    monkeypatch.setattr(m, "DB", db)
    assert A.projection_point("2025-03-15") == full


def test_backtest_time_aware_beats_naive():
    bt = A.backtest("2025-04-20")
    assert bt["available"]
    # Once most deals exist (mid-March on), the time-aware method is much closer. Early in the season it
    # under-projects because deals not yet created are not modelled; that limitation is shown in the UI.
    for r in bt["rows"]:
        if r["made_on"] >= "2025-03-15":
            assert abs(r["time_aware"] - bt["actual_at_event"]) < 3
            assert abs(r["time_aware"] - bt["actual_at_event"]) < abs(r["naive"] - bt["actual_at_event"])
    assert A.backtest("2025-03-20")["available"] is False  # no peeking past as_of


def test_health_flags_and_caution():
    h = {c["campaign_id"]: c for c in A.campaign_health("2025-04-20")["campaigns"]}
    assert h["SC04"]["flag"] == "keep"                       # inbound
    assert h["SC02"]["flag"] != "stop"                       # deck: never stop warm network
    assert h["SC01"]["caution"] and "0 confirmed" in h["SC01"]["caution"]  # scale rule contradicted by data


def test_alerts_include_drought_and_stalls():
    kinds = {a["kind"] for a in A.alerts("2025-04-20")["alerts"]}
    assert {"drought", "stalled", "reversal"} <= kinds
    pace = A.alerts("2025-03-15")["alerts"]
    assert all("task" in a and "ask" in a for a in pace)


def test_budget_is_assumption_and_prorated():
    b = A.budget_summary("2025-04-20")
    assert b["is_assumption"] and all(r["is_assumption"] for r in b["campaigns"])
    early = A.budget_summary("2025-02-01")["total_spent_inr"]
    assert 0 < early < b["total_spent_inr"]


def test_budget_survives_reset(tmp_path, monkeypatch):
    from ingest import ingest
    db = tmp_path / "r.db"
    shutil.copy(m.DB, db)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE campaign_budgets SET budget_inr = 99999 WHERE sponsor_campaign_id = 'SC01'")
    ingest(db_path=db, verbose=False)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT budget_inr FROM campaign_budgets WHERE sponsor_campaign_id='SC01'").fetchone()[0] == 99999


def test_funnels_monotonic_and_bottleneck_only_on_real_drop():
    """Every campaign's funnels count by furthest step reached: steps never increase, warm channels (intros,
    inbound) count as reached even without a 'delivered' event, and a bottleneck needs conversion < 100%."""
    camps = [None] + [c["campaign_id"] for c in m.campaign_performance("2025-04-20")["campaigns"]]
    for cid in camps:
        f = A.funnel_steps("2025-04-20", cid)
        for funnel in (f["outreach"], f["deals"]):
            counts = [s["count"] for s in funnel]
            assert counts == sorted(counts, reverse=True), (cid, counts)
            for s in funnel:
                if s.get("bottleneck"):
                    assert s["conversion_pct"] < 100, (cid, s)
    sc05 = A.funnel_steps("2025-04-20", "SC05")  # creator referrals: introductions, no delivery events
    assert sc05["outreach"][1]["count"] == sc05["outreach"][0]["count"]
    assert not any(s.get("bottleneck") for s in sc05["deals"])
