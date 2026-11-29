import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import metrics as m  # noqa: E402


def test_dedup_removed_import_retries():
    with sqlite3.connect(m.DB) as con:
        for table, key in [("interactions", "interaction_id"), ("qualification", "history_id"), ("opp_history", "history_id")]:
            n, d = con.execute(f"SELECT COUNT(*), COUNT(DISTINCT {key}) FROM {table}").fetchone()
            assert n == d, table


def test_campaigns_reconcile_to_total():
    f = m.funnel()
    rows = m.campaign_performance()["campaigns"]
    assert sum(r["attempts"] for r in rows) == f["outreach_attempts"]
    assert sum(r["opportunities"] for r in rows) == f["opportunities_total"] == 58
    assert sum(r["confirmed"] for r in rows) == f["confirmed_partnerships"]
    assert sum(r["confirmed_value_inr"] for r in rows) == f["confirmed_value_inr"]


def test_latest_version_not_summed():
    f = m.funnel()
    assert sum(f["brand_qualification_status"].values()) <= 180  # one state per brand
    assert sum(f["opportunities_by_stage"].values()) == f["opportunities_total"]


def test_target_version_switch():
    assert m.targets_vs_actuals("2025-03-14")["target_version"] == "Sponsor launch plan"
    assert m.targets_vs_actuals("2025-03-15")["target_version"] == "Sponsor revised plan"


def test_point_in_time_monotonic_and_no_leak():
    early, late = m.funnel("2025-02-01"), m.funnel("2025-04-20")
    assert early["outreach_attempts"] <= late["outreach_attempts"]
    assert m.funnel("2025-01-15")["confirmed_partnerships"] == 0


def test_brands_vs_attempts_are_different_populations():
    f = m.funnel()
    assert f["outreach_attempts"] > f["brands_touched"]


def test_sql_guard():
    assert "error" in m.run_sql("DELETE FROM brands")
    assert "error" in m.run_sql("SELECT 1; DROP TABLE brands")
    assert m.run_sql("SELECT COUNT(*) n FROM brands")["rows"][0]["n"] == 180


def test_current_views_match_metrics():
    """SQL views the chatbot queries must agree with the metrics layer (no counting of history versions)."""
    f = m.funnel()
    r = m.run_sql("SELECT COUNT(*) n, SUM(stage='partner_confirmed') c, SUM(confirmed_value_inr) v FROM opp_current")["rows"][0]
    q = m.run_sql("SELECT SUM(qualification_status='qualified') q FROM qualification_current")["rows"][0]
    assert (r["n"], r["c"], r["v"], q["q"]) == (f["opportunities_total"], f["confirmed_partnerships"],
                                                 f["confirmed_value_inr"], f["qualified_brands"])


def test_sql_nulls_are_json_safe():
    import json
    r = m.run_sql("SELECT origin_interaction_id FROM interactions WHERE origin_interaction_id IS NULL LIMIT 3")
    json.dumps(r, allow_nan=False)  # raises if NaN leaked through
