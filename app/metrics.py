"""Single source of truth for sponsorship metrics.

Every function reads the live SQLite DB (so edited data is reflected immediately)
and is point-in-time: `as_of` is a date 'YYYY-MM-DD', meaning end of that day IST.
Histories use the latest version <= cutoff per entity; nothing later leaks in.
"""
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

DB = Path(__file__).resolve().parent.parent / "data" / "risa.db"
DEFAULT_AS_OF = "2025-04-20"  # history_end
CLOSED_STAGES = {"partner_confirmed", "lost", "withdrawn"}
STAGE_ORDER = ["prospecting", "contacted", "proposal_sent", "negotiating",
               "partner_confirmed", "lost", "withdrawn"]


def _con():
    return sqlite3.connect(DB)


def _nulls(df):
    """SQL NULL -> None (pandas gives NaN, which is not valid JSON and breaks the UI stream)."""
    return df.astype(object).where(df.notna(), None)


def _q(sql, params=()):
    with _con() as con:
        return pd.read_sql_query(sql, con, params=params)


def cutoff(as_of=None):
    d = (as_of or DEFAULT_AS_OF)[:10]
    datetime.strptime(d, "%Y-%m-%d")  # validate
    return f"{d} 23:59:59"


def _latest(table, key, as_of):
    df = _q(f"SELECT * FROM {table} WHERE effective_at <= ?", (cutoff(as_of),))
    if df.empty:
        return df
    return df.sort_values(["effective_at", "history_id"]).groupby(key).tail(1)


def latest_qualification(as_of=None):
    return _latest("qualification", "brand_id", as_of)


def latest_opportunities(as_of=None):
    lat = _latest("opp_history", "opportunity_id", as_of)
    if lat.empty:
        return lat
    opps = _q("SELECT opportunity_id, sponsor_campaign_id, originating_campaign_name, "
              "support_type, primary_contact_name FROM opportunities")
    return lat.merge(opps, on="opportunity_id", how="left")


def _r(n, d):
    return round(100 * n / d, 1) if d else None


# ---------------------------------------------------------------- funnel
def funnel(as_of=None, campaign_id=None, owner_id=None):
    c = cutoff(as_of)
    ix = _q("SELECT * FROM interactions WHERE occurred_at <= ?", (c,))
    q = latest_qualification(as_of)
    o = latest_opportunities(as_of)
    if campaign_id:
        ix = ix[ix.sponsor_campaign_id == campaign_id]
        q = q[q.sponsor_campaign_id == campaign_id] if not q.empty else q
        o = o[o.sponsor_campaign_id == campaign_id] if not o.empty else o
    if owner_id:
        ix = ix[ix.owner_id == owner_id]
        o = o[o.owner_id == owner_id] if not o.empty else o
        b = _q("SELECT brand_id FROM brands WHERE owner_id = ?", (owner_id,))
        q = q[q.brand_id.isin(b.brand_id)] if not q.empty else q

    def att(mask):
        return int(ix[mask].attempt_id.nunique())

    roots = ix.origin_interaction_id.isna()
    replied = ix.event_type == "replied"
    pos = replied & (ix.outcome == "positive")
    stages = o.stage.value_counts().to_dict() if not o.empty else {}
    conf = o[o.stage == "partner_confirmed"] if not o.empty else o
    open_ = o[~o.stage.isin(CLOSED_STAGES)] if not o.empty else o
    out = {
        "as_of": c,
        "filter": {"campaign_id": campaign_id, "owner_id": owner_id},
        "outreach_attempts": att(roots),
        "brands_touched": int(ix.brand_id.nunique()),
        "contacts_touched": int(ix.contact_id.nunique()),
        "delivered_attempts": att(ix.event_type == "delivered"),
        "replied_attempts": att(replied),
        "positive_reply_attempts": att(pos),
        "brands_with_positive_reply": int(ix[pos].brand_id.nunique()),
        "meetings_booked": att(ix.event_type == "meeting_booked"),
        "meetings_held": att(ix.event_type == "meeting_held"),
        "opt_outs": att(ix.event_type == "opt_out"),
        "brand_qualification_status": q.qualification_status.value_counts().to_dict() if not q.empty else {},
        "qualified_brands": int((q.qualification_status == "qualified").sum()) if not q.empty else 0,
        "opportunities_total": int(len(o)),
        "opportunities_by_stage": {s: int(stages.get(s, 0)) for s in STAGE_ORDER},
        "confirmed_partnerships": int(len(conf)),
        "confirmed_value_inr": int(conf.confirmed_value_inr.fillna(0).sum()) if not conf.empty else 0,
        "open_pipeline_count": int(len(open_)),
        "open_pipeline_proposed_inr": int(open_.proposed_value_inr.fillna(0).sum()) if not open_.empty else 0,
    }
    out["rates_pct"] = {
        "reply_rate_of_attempts": _r(out["replied_attempts"], out["outreach_attempts"]),
        "positive_reply_rate_of_attempts": _r(out["positive_reply_attempts"], out["outreach_attempts"]),
        "meeting_held_rate_of_attempts": _r(out["meetings_held"], out["outreach_attempts"]),
        "qualified_of_brands_touched": _r(out["qualified_brands"], out["brands_touched"]),
        "confirmed_of_opportunities": _r(out["confirmed_partnerships"], out["opportunities_total"]),
    }
    out["definitions"] = (
        "outreach_attempts = distinct attempt_id with a root touch (outreach_sent, introduction_received, "
        "web_inbound); delivered_attempts only exists for OUTBOUND channels (email, linkedin): introductions and "
        "inbound form submissions arrive warm and have no delivery step, so never divide replies by delivered across "
        "channels; replies/meetings counted per attempt; qualified_brands = brands whose LATEST "
        "qualification <= as_of is 'qualified'; confirmed = opportunities whose LATEST stage is "
        "partner_confirmed; confirmed_value_inr is reported partnership value, NOT cash collected.")
    return out


def campaign_performance(as_of=None):
    camps = _q("SELECT sponsor_campaign_id, campaign_name, channel, owner_name FROM campaigns_effective")
    rows = []
    for _, cp in camps.iterrows():
        f = funnel(as_of, campaign_id=cp.sponsor_campaign_id)
        rows.append({
            "campaign_id": cp.sponsor_campaign_id, "campaign": cp.campaign_name,
            "channel": cp.channel, "owner": cp.owner_name,
            "attempts": f["outreach_attempts"], "brands_touched": f["brands_touched"],
            "replied": f["replied_attempts"], "positive_replies": f["positive_reply_attempts"],
            "meetings_held": f["meetings_held"], "qualified_brands": f["qualified_brands"],
            "opportunities": f["opportunities_total"],
            "confirmed": f["confirmed_partnerships"], "confirmed_value_inr": f["confirmed_value_inr"],
            "open_pipeline_inr": f["open_pipeline_proposed_inr"],
            "reply_rate_pct": f["rates_pct"]["reply_rate_of_attempts"],
            "positive_rate_pct": f["rates_pct"]["positive_reply_rate_of_attempts"],
            "confirmed_per_100_attempts": _r(f["confirmed_partnerships"], f["outreach_attempts"]),
        })
    return {"as_of": cutoff(as_of), "campaigns": rows,
            "note": "Campaign attribution is observational (originating campaign at creation), not causal."}


def targets_vs_actuals(as_of=None):
    c = cutoff(as_of)
    t = _q("SELECT * FROM targets WHERE effective_at <= ? ORDER BY effective_at", (c,))
    ev = _q("SELECT * FROM event").iloc[0]
    f = funnel(as_of)
    if t.empty:
        return {"as_of": c, "error": "No target version in effect at this date."}
    tv = t.iloc[-1]
    days_left = (datetime.strptime(ev.event_starts_at[:10], "%Y-%m-%d")
                 - datetime.strptime(c[:10], "%Y-%m-%d")).days
    res = {"as_of": c, "target_version": tv.target_version, "target_effective_at": tv.effective_at,
           "all_target_versions": t[["target_version", "effective_at", "qualified_brands_goal",
                                     "confirmed_partnerships_goal"]].to_dict("records"),
           "event_starts_at": ev.event_starts_at, "days_to_event": days_left}
    for k, goal in [("qualified_brands", tv.qualified_brands_goal),
                    ("confirmed_partnerships", tv.confirmed_partnerships_goal)]:
        actual = f[k]
        gap = int(goal) - actual
        res[k] = {"goal": int(goal), "actual": actual, "gap": gap, "pct_of_goal": _r(actual, goal),
                  "needed_per_week": round(gap / (days_left / 7), 2) if days_left > 0 and gap > 0 else None}
    res["confirmed_value_inr"] = f["confirmed_value_inr"]
    res["note"] = "Targets exist only for qualified brands and confirmed partnerships; there is no INR target in the data."
    return res


def pipeline(as_of=None, stage=None, stalled_days=14):
    c = cutoff(as_of)
    hist = _q("SELECT * FROM opp_history WHERE effective_at <= ?", (c,)).sort_values(["effective_at", "history_id"])
    lat = latest_opportunities(as_of)
    if lat.empty:
        return {"as_of": c, "opportunities": []}
    asof_dt = datetime.strptime(c, "%Y-%m-%d %H:%M:%S")
    rows = []
    for _, r in lat.iterrows():
        h = hist[hist.opportunity_id == r.opportunity_id]
        since = r.effective_at
        for _, v in h[::-1].iterrows():  # walk back while stage unchanged
            if v.stage != r.stage:
                break
            since = v.effective_at
        days = (asof_dt - datetime.strptime(since, "%Y-%m-%d %H:%M:%S")).days
        rows.append({"opportunity_id": r.opportunity_id, "brand": r.brand_name, "brand_id": r.brand_id,
                     "stage": r.stage, "proposed_value_inr": int(r.proposed_value_inr or 0),
                     "confirmed_value_inr": int(r.confirmed_value_inr or 0), "owner": r.owner_name,
                     "originating_campaign": r.originating_campaign_name, "support_type": r.support_type,
                     "stage_since": since, "days_in_stage": days,
                     "stalled": r.stage not in CLOSED_STAGES and days > stalled_days})
    df = pd.DataFrame(rows)
    if stage:
        df = df[df.stage == stage]
    df = df.sort_values(["stalled", "days_in_stage"], ascending=False)
    return {"as_of": c, "stalled_threshold_days": stalled_days, "count": len(df),
            "stalled_count": int(df.stalled.sum()), "opportunities": df.to_dict("records")}


def all_owners():
    """Every team member who owns a brand, deal or campaign (some own deals but no brands)."""
    return _q("SELECT DISTINCT owner_id, owner_name FROM (SELECT owner_id, owner_name FROM brands UNION "
              "SELECT owner_id, owner_name FROM opp_history UNION SELECT owner_id, owner_name FROM campaigns_effective) "
              "ORDER BY owner_name")


def owner_performance(as_of=None):
    owners = all_owners()
    rows = []
    for _, ow in owners.iterrows():
        f = funnel(as_of, owner_id=ow.owner_id)
        rows.append({"owner_id": ow.owner_id, "owner": ow.owner_name,
                     "attempts": f["outreach_attempts"], "positive_replies": f["positive_reply_attempts"],
                     "meetings_held": f["meetings_held"], "qualified_brands": f["qualified_brands"],
                     "confirmed": f["confirmed_partnerships"], "confirmed_value_inr": f["confirmed_value_inr"],
                     "open_pipeline_inr": f["open_pipeline_proposed_inr"]})
    return {"as_of": cutoff(as_of), "owners": rows}


TREND_METRICS = ["outreach_attempts", "positive_reply_attempts", "meetings_held",
                 "qualified_brands", "confirmed_partnerships", "confirmed_value_inr",
                 "open_pipeline_proposed_inr"]


def trend(metric, start="2025-01-19", end=DEFAULT_AS_OF, campaign_id=None):
    if metric not in TREND_METRICS:
        return {"error": f"Unknown metric. Choose from {TREND_METRICS}"}
    d, e = datetime.strptime(start[:10], "%Y-%m-%d"), datetime.strptime(end[:10], "%Y-%m-%d")
    pts = []
    while d <= e:
        ds = d.strftime("%Y-%m-%d")
        pts.append({"as_of": ds, metric: funnel(ds, campaign_id=campaign_id)[metric]})
        d += timedelta(days=7)
    return {"metric": metric, "cumulative_weekly_snapshots": pts}


def brand_detail(brand_id, as_of=None):
    c = cutoff(as_of)
    b = _q("SELECT * FROM brands WHERE brand_id = ?", (brand_id,))
    if b.empty:
        return {"error": f"No brand with id {brand_id}"}
    ix = _q("SELECT event_type, outcome, campaign_name, contact_name, occurred_at FROM interactions "
            "WHERE brand_id = ? AND occurred_at <= ? ORDER BY occurred_at", (brand_id, c))
    qh = _q("SELECT qualification_status, reason, effective_at FROM qualification "
            "WHERE brand_id = ? AND effective_at <= ? ORDER BY effective_at", (brand_id, c))
    p = pipeline(as_of)
    return {"as_of": c, "brand": b.iloc[0].to_dict(),
            "contacts": _q("SELECT contact_id, contact_name, job_title FROM contacts WHERE brand_id = ?",
                           (brand_id,)).to_dict("records"),
            "qualification_history": qh.to_dict("records"),
            "interactions": _nulls(ix).to_dict("records"),
            "opportunities": [o for o in p["opportunities"] if o["brand_id"] == brand_id],
            "activations": _q("SELECT attendee_campaign_name, activation_note, linked_at FROM activations "
                              "WHERE brand_id = ?", (brand_id,)).to_dict("records")}


def resolve_entity(name):
    n = f"%{name.strip()}%"
    return {
        "brands": _q("SELECT brand_id, brand_name, industry, owner_name FROM brands WHERE brand_name LIKE ?", (n,)).to_dict("records"),
        "contacts": _q("SELECT contact_id, contact_name, job_title, brand_name FROM contacts WHERE contact_name LIKE ?", (n,)).head(15).to_dict("records"),
        "campaigns": _q("SELECT sponsor_campaign_id, campaign_name, channel FROM campaigns_effective WHERE campaign_name LIKE ? OR channel LIKE ?", (n, n)).to_dict("records"),
        "owners": _q("SELECT DISTINCT owner_id, owner_name FROM brands WHERE owner_name LIKE ?", (n,)).to_dict("records"),
    }


# ---------------------------------------------------------------- sql escape hatch
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|pragma|vacuum)\b", re.I)


def run_sql(sql, limit=200):
    s = sql.strip().rstrip(";")
    if not re.match(r"^\s*(select|with)\b", s, re.I) or _FORBIDDEN.search(s) or ";" in s:
        return {"error": "Only a single read-only SELECT statement is allowed."}
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        df = pd.read_sql_query(s, con)
    except Exception as e:  # surface SQL errors to the model so it can retry
        return {"error": str(e)}
    finally:
        con.close()
    return {"row_count": len(df), "truncated": len(df) > limit, "rows": _nulls(df.head(limit)).to_dict("records")}


SCHEMA_DOC = """IMPORTANT - prefer these clean views (one row per entity, CURRENT state = latest version, deduplicated):
opp_current(opportunity_id, opportunity_name, brand_id, brand_name, stage, proposed_value_inr, confirmed_value_inr, owner_id, owner_name, stage_effective_at, sponsor_campaign_id, originating_campaign_name, support_type, primary_contact_name, created_at)
qualification_current(brand_id, brand_name, qualification_status, reason, source_campaign_name, sponsor_campaign_id, effective_at)
interactions_clean (same columns as interactions, exact duplicates removed)
NEVER count or sum rows of opp_history or qualification to get opportunity/brand counts or values: they hold one row per VERSION.
For an earlier date, take the latest version <= that date per entity, e.g.
  SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY opportunity_id ORDER BY effective_at DESC) rn FROM opp_history WHERE effective_at <= '2025-03-31 23:59:59') WHERE rn = 1
Base tables (timestamps 'YYYY-MM-DD HH:MM:SS' IST):
event(event_name, history_start, history_end, event_starts_at, event_ends_at, timezone, currency)
targets(effective_at, qualified_brands_goal, confirmed_partnerships_goal, target_version)
brands(brand_name, industry, owner_name, created_at, brand_id, owner_id)
contacts(contact_name, job_title, brand_name, created_at, contact_id, brand_id)
campaigns(campaign_name, channel, objective, audience, owner_name, planned_start_at, planned_end_at, created_at, sponsor_campaign_id, owner_id)
interactions(brand_name, contact_name, campaign_name, channel, event_type, outcome, summary, occurred_at, interaction_id, attempt_id, origin_interaction_id, brand_id, contact_id, sponsor_campaign_id, owner_id)
  event_type: outreach_sent|delivered|replied|meeting_booked|meeting_held|opt_out|introduction_received|web_inbound
  outcome: sent|delivered|positive|neutral|not_interested|wrong_contact|scheduled|attended|do_not_contact|introduced|interest_submitted
qualification(brand_name, qualification_status, reason, source_campaign_name, effective_at, history_id, brand_id, sponsor_campaign_id)  -- FULL-STATE HISTORY: take latest per brand_id
opportunities(opportunity_name, brand_name, primary_contact_name, originating_campaign_name, support_type, created_at, opportunity_id, brand_id, primary_contact_id, sponsor_campaign_id)
opp_history(opportunity_name, brand_name, stage, proposed_value_inr, confirmed_value_inr, owner_name, effective_at, history_id, opportunity_id, brand_id, owner_id)  -- FULL-STATE HISTORY: take latest per opportunity_id; never SUM across versions
activations(brand_name, opportunity_name, attendee_campaign_name, activation_note, linked_at, activation_id, brand_id, opportunity_id, attendee_campaign_id)
tasks(task_id, title, owner_name, due_date, linked_entity, rationale, status, created_at)
campaign_budgets(sponsor_campaign_id, budget_inr, planned_spend_inr, basis, is_assumption)  -- SIMULATED assumptions
collections(opportunity_id, status[po_raised|invoiced|paid|written_off], amount_inr, event_date, due_date, source[team|simulated])  -- app-entered cash records"""

DATA_LIMITS = {
    "not_in_data": [
        "Cash actually received / bank receipts in the SOURCE data (confirmed_value_inr is a reported amount, not cash). "
        "The app may hold team-entered or simulated collection records: use get_cash_status and label them as such.",
        "Actual marketing spend per sponsor campaign. The app holds SIMULATED budgets (get_budget_summary), clearly "
        "labelled assumptions; any cost or ROI figure is assumption-based, not observed.",
        "Causal impact of campaigns or sponsor activations (associations only).",
        "Anything after 2025-04-20 (history_end) or before 2025-01-15.",
        "Reasons a deal was lost beyond the stage label; sponsor satisfaction; deliverables.",
        "Attendee/footfall numbers (separate attendee dataset, not loaded).",
    ],
    "coverage": "CampusFest 2025 (fictional), 12-13 Apr 2025; records 15 Jan - 20 Apr 2025; INR.",
}


# ---------------------------------------------------------------- tasks
TASK_STATUSES = ("todo", "in_progress", "done")
TASK_FIELDS = ("title", "owner_name", "due_date", "linked_entity", "rationale", "status", "priority")


def list_tasks(status=None):
    if status == "open":  # legacy alias used by the chatbot tool
        sql, params = "SELECT * FROM tasks WHERE status != 'done' ORDER BY task_id DESC", ()
    else:
        sql = "SELECT * FROM tasks" + (" WHERE status = ?" if status else "") + " ORDER BY task_id DESC"
        params = (status,) if status else ()
    rows = _nulls(_q(sql, params)).to_dict("records")
    for r in rows:
        r["entity_ids"] = json.loads(r["entity_ids"]) if r.get("entity_ids") else []
    return {"tasks": rows}


def create_task(title, owner_name=None, due_date=None, linked_entity=None, rationale=None,
                suggestion_key=None, kind=None, entity_ids=None, priority=None, status="todo"):
    with _con() as con:
        cur = con.execute(
            "INSERT INTO tasks (title, owner_name, due_date, linked_entity, rationale, suggestion_key, kind, entity_ids, "
            "priority, status, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?, datetime('now','localtime'))",
            (title, owner_name, due_date, linked_entity, rationale, suggestion_key, kind,
             json.dumps(entity_ids) if entity_ids else None, priority, status if status in TASK_STATUSES else "todo"))
        return {"created_task_id": cur.lastrowid}


def update_task(task_id, **fields):
    fields = {k: v for k, v in fields.items() if k in TASK_FIELDS and v is not None}
    if "status" in fields and fields["status"] not in TASK_STATUSES:
        fields["status"] = "done" if fields["status"] in ("closed", "complete") else "todo"
    if not fields:
        return {"task_id": task_id, "updated": []}
    sets = ", ".join(f"{k} = ?" for k in fields) + ", updated_at = datetime('now','localtime')"
    with _con() as con:
        con.execute(f"UPDATE tasks SET {sets} WHERE task_id = ?", (*fields.values(), task_id))
    return {"task_id": task_id, "updated": list(fields)}


def update_task_status(task_id, status):
    return update_task(task_id, status=status)
