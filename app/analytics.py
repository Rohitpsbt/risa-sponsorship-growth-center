"""Dashboard analytics built on metrics.py. Every function is point-in-time (`as_of`, end of day IST)
and reads the live DB, so edits show up immediately. Simulated budgets are flagged is_assumption.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

import manage as mg
import metrics as m

ROOT = Path(__file__).resolve().parent.parent


def _ensure_schema():
    """Idempotent migrations (CREATE IF NOT EXISTS / add-missing-columns) so any entry point sees the full schema."""
    import db
    if db.IS_PG:
        return  # Postgres: store.ensure_tables / ingest manage the schema (once per schema version)
    if Path(m.DB).exists():
        from ingest import ensure_manage_schema, ensure_task_schema
        ensure_task_schema(m.DB)
        ensure_manage_schema(m.DB)


_ensure_schema()
THRESHOLDS_FILE = ROOT / "data" / "thresholds.json"
OPEN_STAGES = ["prospecting", "contacted", "proposal_sent", "negotiating"]
DEAL_STEPS = ["prospecting", "contacted", "proposal_sent", "negotiating", "partner_confirmed"]


def thresholds():
    """Deck defaults from data/thresholds.json, overridden by edits saved in the DB (the file system is read-only
    on serverless hosting, so edits never write the file)."""
    t = json.loads(THRESHOLDS_FILE.read_text())
    try:
        row = m._q("SELECT value FROM app_settings WHERE key = 'thresholds'")
        if len(row):
            t = json.loads(row.value[0])
    except Exception:
        pass
    return t


def save_thresholds(t):
    with m._con() as c:
        c.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", ("thresholds", json.dumps(t)))


def _d(s):
    return datetime.strptime(str(s)[:10], "%Y-%m-%d")


def _asof(as_of):
    return (as_of or m.DEFAULT_AS_OF)[:10]


def _event():
    return m._q("SELECT * FROM event").iloc[0]


def program_week(as_of, start=None):
    start = _d(start or thresholds()["program_start"])
    return max(1, (_d(_asof(as_of)) - start).days // 7 + 1)


def _history(as_of):
    return m._q("SELECT * FROM opp_history WHERE effective_at <= ?", (m.cutoff(as_of),))


def _first_confirmations(as_of):
    """opportunity_id -> first date it reached partner_confirmed (as of)."""
    h = _history(as_of)
    h = h[h.stage == "partner_confirmed"]
    return h.groupby("opportunity_id").effective_at.min() if not h.empty else pd.Series(dtype=str)


# ------------------------------------------------------------------ pace
def weekly_series(as_of=None, campaign_id=None):
    """Cumulative confirmed / qualified / value at each weekly snapshot, with the target in effect that week."""
    end = _d(_asof(as_of))
    d = _d(thresholds()["program_start"])
    targets = m._q("SELECT * FROM targets ORDER BY effective_at")
    pts = []
    while d <= end + timedelta(days=6):
        snap = min(d, end)
        ds = snap.strftime("%Y-%m-%d")
        f = m.funnel(ds, campaign_id=campaign_id)
        tv = targets[targets.effective_at <= m.cutoff(ds)]
        pt = {"as_of": ds, "week": program_week(ds), "confirmed": f["confirmed_partnerships"],
              "qualified": f["qualified_brands"], "confirmed_value_inr": f["confirmed_value_inr"],
              "positive_replies": f["positive_reply_attempts"], "attempts": f["outreach_attempts"]}
        if not tv.empty and not campaign_id:
            pt["confirmed_goal"] = int(tv.iloc[-1].confirmed_partnerships_goal)
            pt["qualified_goal"] = int(tv.iloc[-1].qualified_brands_goal)
        pts.append(pt)
        if snap == end:
            break
        d += timedelta(days=7)
    return pts


def last_confirmation(as_of=None):
    fc = _first_confirmations(as_of)
    if fc.empty:
        return None
    last = fc.max()
    return {"date": last[:10], "days_since": (_d(_asof(as_of)) - _d(last)).days,
            "opportunity_id": fc.idxmax()}


# ------------------------------------------------------------------ funnels
def funnel_steps(as_of=None, campaign_id=None):
    """Two funnels over different populations (per the data guide): outreach ATTEMPTS and DEALS by stage reached.
    Qualified brands is reported as the bridge, not divided into either funnel."""
    f = m.funnel(as_of, campaign_id=campaign_id)
    outreach = _outreach_reached(as_of, campaign_id)
    h = _history(as_of)
    opps = m._q("SELECT opportunity_id, sponsor_campaign_id FROM opportunities")
    if campaign_id:
        h = h[h.opportunity_id.isin(opps[opps.sponsor_campaign_id == campaign_id].opportunity_id)]
    reached = h.groupby("opportunity_id").stage.apply(set) if not h.empty else pd.Series(dtype=object)
    order = {s: i for i, s in enumerate(DEAL_STEPS)}
    furthest = reached.apply(lambda ss: max((order.get(s, -1) for s in ss), default=-1)) if len(reached) else reached
    deals = [(lbl, int((furthest >= i).sum()) if len(furthest) else 0) for i, lbl in
             enumerate(["Deal created", "Contacted", "Proposal sent", "Negotiating", "Reached confirmed"])]

    def steps(rows):
        out = []
        for i, (label, n) in enumerate(rows):
            prev = rows[i - 1][1] if i else None
            out.append({"label": label, "count": n,
                        "conversion_pct": round(100 * n / prev, 1) if prev else None})
        # Flag the biggest drop-off only where something is actually lost (conversion below 100%).
        cands = [s for s in out[1:] if s["conversion_pct"] is not None and s["conversion_pct"] < 100]
        if cands:
            min(cands, key=lambda s: s["conversion_pct"])["bottleneck"] = True
        return out

    return {"as_of": m.cutoff(as_of), "outreach": steps(outreach), "deals": steps(deals),
            "bridge": {"brands_touched": f["brands_touched"], "brands_with_positive_reply": f["brands_with_positive_reply"],
                       "qualified_brands": f["qualified_brands"]},
            "confirmed_now": f["confirmed_partnerships"],
            "note": "Attempts and deals are different populations; conversion is only computed within each funnel. "
                    "Both funnels count each attempt / deal by the furthest step it reached, so steps never increase. "
                    "'Reached the contact' = delivered (email, LinkedIn) or arrived warm (introduction, inbound form), "
                    "which have no delivery step. 'Reached confirmed' includes deals later withdrawn or lost."}


OUTREACH_STEPS = ["Outreach attempts", "Reached the contact", "Replied", "Positive reply", "Meeting held"]


def _outreach_reached(as_of=None, campaign_id=None):
    """Outreach funnel by FURTHEST step each attempt reached (monotonic by construction).
    Warm channels (introduction_received / web_inbound roots) have no 'delivered' event: the contact is
    already reached, so they count as reached rather than as undelivered."""
    ix = m._q("SELECT attempt_id, event_type, outcome, origin_interaction_id, sponsor_campaign_id FROM interactions "
              "WHERE occurred_at <= ?", (m.cutoff(as_of),))
    if campaign_id:
        ix = ix[ix.sponsor_campaign_id == campaign_id]
    roots = set(ix[ix.origin_interaction_id.isna()].attempt_id)
    level = {}
    for r in ix.itertuples():
        if r.attempt_id not in roots:
            continue
        lv = 0
        if r.event_type in ("delivered", "introduction_received", "web_inbound"):
            lv = 1
        elif r.event_type == "replied":
            lv = 3 if r.outcome == "positive" else 2
        elif r.event_type == "meeting_booked":
            lv = 3
        elif r.event_type == "meeting_held":
            lv = 4
        level[r.attempt_id] = max(level.get(r.attempt_id, 0), lv)
    return [(lbl, sum(1 for v in level.values() if v >= i)) for i, lbl in enumerate(OUTREACH_STEPS)]


# ------------------------------------------------------------------ projection
def _ts(s):
    return datetime.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S")


def stage_model(as_of=None, dwell_pct=90):
    """Learned only from history <= as_of (no leakage):
    - p_confirm[stage]: share of ALL deals that reached the stage and are confirmed (open deals count as not-yet)
    - dwell_limit[stage]: 90th-percentile days that eventually-confirmed deals spent in that stage.
      An open deal sitting longer than this is treated as stale (it rarely closes before the event)."""
    import numpy as np
    h = _history(as_of).sort_values(["opportunity_id", "effective_at", "history_id"])
    if h.empty:
        return {"p_confirm": {}, "dwell_limit_days": {}, "sample": 0}
    lat = h.groupby("opportunity_id").tail(1).set_index("opportunity_id").stage
    reached = h.groupby("opportunity_id").stage.apply(set)
    conf = set(lat[lat == "partner_confirmed"].index)
    dwell = {s: [] for s in OPEN_STAGES}
    for oid, g in h[h.opportunity_id.isin(conf)].groupby("opportunity_id"):
        rows = g.drop_duplicates("stage", keep="first")[["stage", "effective_at"]].values.tolist()
        for (s1, t1), (_, t2) in zip(rows, rows[1:]):
            if s1 in dwell:
                dwell[s1].append((_ts(t2) - _ts(t1)).days)
    p, lim, n = {}, {}, {}
    for s in OPEN_STAGES:
        ids = [o for o, ss in reached.items() if s in ss]
        n[s] = len(ids)
        p[s] = round(sum(o in conf for o in ids) / len(ids), 3) if ids else 0.0
        lim[s] = float(np.percentile(dwell[s], dwell_pct)) if dwell[s] else None
    return {"p_confirm": p, "dwell_limit_days": lim, "deals_reached": n, "confirmed_sample": len(conf)}


def projection_point(a, method="time_aware"):
    """Expected confirmations at event day, as estimated on date `a`."""
    model = stage_model(a)
    pipe = [o for o in m.pipeline(a)["opportunities"] if o["stage"] in OPEN_STAGES]
    if method == "naive":  # closed-deal win rate, ignores time; kept to show why it was rejected
        h = _history(a)
        lat = h.sort_values(["effective_at", "history_id"]).groupby("opportunity_id").tail(1).set_index("opportunity_id").stage
        closed = lat[lat.isin(["partner_confirmed", "lost", "withdrawn"])]
        reached = h[h.opportunity_id.isin(closed.index)].groupby("opportunity_id").stage.apply(set)
        rate = {s: (lambda ids: sum(closed[o] == "partner_confirmed" for o in ids) / len(ids) if ids else 0)(
            [o for o, ss in reached.items() if s in ss]) for s in OPEN_STAGES}
        live = pipe
    else:
        rate = model["p_confirm"]
        lim = model["dwell_limit_days"]
        live = [o for o in pipe if lim.get(o["stage"]) is None or o["days_in_stage"] <= lim[o["stage"]]]
    exp_n = sum(rate.get(o["stage"], 0) for o in live)
    exp_v = sum(rate.get(o["stage"], 0) * o["proposed_value_inr"] for o in live)
    return {"confirmed": round(m.funnel(a)["confirmed_partnerships"] + exp_n, 1),
            "added_value_inr": int(exp_v), "live_deals": len(live), "open_deals": len(pipe)}


def projection(as_of=None):
    a = _asof(as_of)
    event_day = _d(_event().event_starts_at)
    f = m.funnel(a)
    goal = m.targets_vs_actuals(a).get("confirmed_partnerships", {}).get("goal")
    model = stage_model(a)
    if _d(a) >= event_day:
        res = {"status": "event_over", "goal": goal, "confirmed_now": f["confirmed_partnerships"],
               "confirmed_at_event": m.funnel(event_day.strftime("%Y-%m-%d"))["confirmed_partnerships"]}
    else:
        pt = projection_point(a)
        fc = _first_confirmations(a)
        recent = int((fc >= (_d(a) - timedelta(days=28)).strftime("%Y-%m-%d")).sum()) if not fc.empty else 0
        weeks_left = max(0.0, (event_day - _d(a)).days / 7)
        res = {"status": "projecting", "goal": goal, "confirmed_now": f["confirmed_partnerships"],
               "weighted": {"confirmed": pt["confirmed"], "value_inr": f["confirmed_value_inr"] + pt["added_value_inr"],
                            "added_value_inr": pt["added_value_inr"], "live_deals": pt["live_deals"],
                            "open_deals": pt["open_deals"],
                            "method": "Confirmed so far + for each open deal still moving at a normal pace, the share of deals "
                                      "reaching its stage that got confirmed. Deals stuck longer than 90% of successful "
                                      "deals were in that stage are counted as unlikely to close."},
               "run_rate": {"confirmed": round(f["confirmed_partnerships"] + recent / 4 * weeks_left, 1),
                            "per_week": recent / 4, "method": "Confirmations in the last 28 days / 4, times weeks to event."},
               "weeks_to_event": round(weeks_left, 1),
               "limitation": "Does not model deals that have not been created yet, so early-season projections run low."}
    res["model"] = model
    res["backtest"] = backtest(a)
    return res


def backtest(as_of, made_on=("2025-03-01", "2025-03-15", "2025-03-29")):
    """What each method would have predicted on earlier dates vs the actual count on event day.
    Shown only once event day is inside the selected data (never peeks past as_of)."""
    event_day = _d(_event().event_starts_at).strftime("%Y-%m-%d")
    if _asof(as_of) < event_day:
        return {"available": False, "reason": "Backtest appears once the selected date is on or after the event."}
    actual = m.funnel(event_day)["confirmed_partnerships"]
    rows = [{"made_on": d, "confirmed_then": m.funnel(d)["confirmed_partnerships"],
             "time_aware": projection_point(d)["confirmed"], "naive": projection_point(d, "naive")["confirmed"]}
            for d in made_on if d < event_day]
    return {"available": True, "actual_at_event": actual, "rows": rows}


# ------------------------------------------------------------------ cash collected (team-entered / simulated)
def cash_summary(as_of=None):
    """Cash collection for confirmed partnerships as of a date. The source dataset has NO payment data:
    every figure here comes from team-entered (or clearly simulated) collection records."""
    import statistics
    a = _asof(as_of)
    th = thresholds()
    lat = m.latest_opportunities(a)
    conf = lat[lat.stage == "partner_confirmed"] if not lat.empty else lat
    tracking = int(m._q("SELECT COUNT(*) n FROM collections WHERE event_date <= ?", (a,)).n[0]) > 0
    simulated = int(m._q("SELECT COUNT(*) n FROM collections WHERE source = 'simulated' AND event_date <= ?", (a,)).n[0]) > 0
    deals, days_to_po = [], []
    with mg._con() as con:
        for _, r in conf.iterrows():
            first, value = mg._confirmation(con, r.opportunity_id, a)
            st = mg.collection_state(con, r.opportunity_id, a)
            age = (_d(a) - _d(first)).days if first else 0
            if st["po_date"]:
                days_to_po.append((_d(st["po_date"]) - _d(first)).days)
            state = ("written_off" if st["written_off"] else "paid" if value and st["paid"] >= value else
                     "part_paid" if st["paid"] else "invoiced" if st["invoice_date"] else "po_raised" if st["po_date"] else "no_po")
            overdue = state in ("invoiced", "part_paid") and st["due_date"] and st["due_date"] < a
            deals.append({"opportunity_id": r.opportunity_id, "brand": r.brand_name, "owner": r.owner_name,
                          "confirmed_on": first, "confirmed_value_inr": value, "collected_inr": st["paid"], "state": state,
                          "po_date": st["po_date"], "invoice_date": st["invoice_date"], "due_date": st["due_date"],
                          "days_since_confirmed": age, "overdue": bool(overdue), "simulated": st["simulated"]})
    cv = sum(x["confirmed_value_inr"] for x in deals)
    col = sum(x["collected_inr"] for x in deals)
    eligible = [x for x in deals if x["days_since_confirmed"] >= 7]  # deck bet 2: PO raised within 7 days
    po7 = [x for x in eligible if x["po_date"] and (_d(x["po_date"]) - _d(x["confirmed_on"])).days <= 7]
    po7_pct = round(100 * len(po7) / len(eligible), 1) if eligible else None
    rule = None
    if tracking and po7_pct is not None:
        rule = ("scale" if po7_pct >= 70 else "change" if po7_pct >= 40 else "stop" if program_week(a) >= 8 else "change")
    curve = []
    if tracking:
        d = _d(th["program_start"])
        while d <= _d(a) + timedelta(days=6):
            ds = min(d, _d(a)).strftime("%Y-%m-%d")
            paid = m._q("SELECT COALESCE(SUM(amount_inr), 0) s FROM collections WHERE status = 'paid' AND event_date <= ?", (ds,)).s[0]
            curve.append({"as_of": ds, "collected_inr": int(paid)})
            if ds == a:
                break
            d += timedelta(days=7)
    count = {s_: sum(1 for x in deals if x["state"] == s_) for s_ in ("no_po", "po_raised", "invoiced", "part_paid", "paid", "written_off")}
    return {"as_of": a, "tracking": tracking, "simulated": simulated, "confirmed_value_inr": cv, "collected_inr": col,
            "collection_rate_pct": round(100 * col / cv, 1) if cv and tracking else None,
            "outstanding_invoiced_inr": sum(x["confirmed_value_inr"] - x["collected_inr"] for x in deals if x["state"] in ("invoiced", "part_paid")),
            "overdue_count": sum(1 for x in deals if x["overdue"]), "no_po_over_7d": [x for x in deals if x["state"] == "no_po" and x["days_since_confirmed"] > 7],
            "po_within_7d_pct": po7_pct if tracking else None, "median_days_to_po": statistics.median(days_to_po) if days_to_po else None,
            "early_cash_rule": rule, "by_state": count, "deals": deals, "curve": curve,
            "note": "The sponsor dataset contains no payment data. Cash figures come only from collection records entered in this app"
                    + (" and include a SIMULATED sample scenario (assumed lags)." if simulated else ".")
                    + (" No collections are recorded yet, so cash collected is unknown, not zero." if not tracking else "")}


# ------------------------------------------------------------------ budgets (ASSUMPTION)
def budget_summary(as_of=None):
    a = _asof(as_of)
    b = m._q("SELECT b.*, c.campaign_name, c.planned_start_at, c.planned_end_at FROM campaign_budgets b "
             "JOIN campaigns_effective c USING (sponsor_campaign_id)")
    perf = {c["campaign_id"]: c for c in m.campaign_performance(a)["campaigns"]}
    rows = []
    for _, r in b.iterrows():
        start, end = _d(r.planned_start_at), _d(r.planned_end_at)
        total_days = max(1, (end - start).days + 1)
        frac = min(1.0, mg.active_days(r.sponsor_campaign_id, str(r.planned_start_at), str(r.planned_end_at), a) / total_days)
        spent = int(round(r.planned_spend_inr * frac))
        p = perf.get(r.sponsor_campaign_id, {})

        def per(n):
            return int(spent / n) if n else None
        rows.append({"campaign_id": r.sponsor_campaign_id, "campaign": r.campaign_name,
                     "budget_inr": int(r.budget_inr), "planned_spend_inr": int(r.planned_spend_inr),
                     "spent_to_date_inr": spent, "budget_used_pct": round(100 * spent / r.budget_inr, 1) if r.budget_inr else None,
                     "cost_per_positive_reply_inr": per(p.get("positive_replies")),
                     "cost_per_qualified_brand_inr": per(p.get("qualified_brands")),
                     "cost_per_confirmed_inr": per(p.get("confirmed")),
                     "confirmed_value_per_rupee": round(p.get("confirmed_value_inr", 0) / spent, 1) if spent else None,
                     "basis": r.basis, "is_assumption": True})
    tot_b = sum(x["budget_inr"] for x in rows)
    tot_s = sum(x["spent_to_date_inr"] for x in rows)
    return {"as_of": m.cutoff(a), "campaigns": rows, "total_budget_inr": tot_b, "total_spent_inr": tot_s,
            "is_assumption": True,
            "note": "Budgets and spend are SIMULATED planning assumptions (no spend data in the source). "
                    "Spend accrues linearly over the days each campaign was active (not paused or stopped) in its planned window."}


# ------------------------------------------------------------------ health (deck thresholds)
def _intros_by_week(as_of, campaign_id, weeks=3):
    a = _d(_asof(as_of))
    ix = m._q("SELECT occurred_at, attempt_id FROM interactions WHERE sponsor_campaign_id=? AND occurred_at <= ? "
              "AND origin_interaction_id IS NULL", (campaign_id, m.cutoff(as_of)))
    out = []
    for w in range(weeks):
        hi, lo = a - timedelta(days=7 * w), a - timedelta(days=7 * (w + 1))
        n = ix[(ix.occurred_at > lo.strftime("%Y-%m-%d 23:59:59")) & (ix.occurred_at <= hi.strftime("%Y-%m-%d 23:59:59"))].attempt_id.nunique()
        out.append(int(n))
    return out  # [this week, last week, 2 weeks ago]


def campaign_health(as_of=None):
    """Deck rules per bet. A campaign whose planned window has ended is judged on its final active date."""
    a = _asof(as_of)
    ends = m._q("SELECT sponsor_campaign_id, planned_end_at FROM campaigns_effective").set_index("sponsor_campaign_id").planned_end_at
    if all(a > str(e)[:10] for e in ends):
        out = _health_at(min(a, max(str(e)[:10] for e in ends)), ended_all=True)
        out["as_of"] = m.cutoff(a)
        return out
    return _health_at(a)


def _health_at(a, ended_all=False):
    th = thresholds()
    week = program_week(a)
    perf = m.campaign_performance(a)["campaigns"]
    steps = {c["campaign_id"]: funnel_steps(a, c["campaign_id"]) for c in perf}
    camps = m._q("SELECT sponsor_campaign_id, planned_end_at FROM campaigns_effective").set_index("sponsor_campaign_id")
    out = []
    for c in perf:
        cid = c["campaign_id"]
        bet = th["bets"].get(cid, "cold")
        proposals = next(s["count"] for s in steps[cid]["deals"] if s["label"] == "Proposal sent")
        pos_rate = c["positive_rate_pct"] or 0
        per_1000 = round(1000 * proposals / c["attempts"], 1) if c["attempts"] else 0
        evidence = {"positive_rate_pct": pos_rate, "proposals": proposals, "proposals_per_1000_attempts": per_1000,
                    "attempts": c["attempts"], "confirmed": c["confirmed"], "program_week": week}
        ended = ended_all or a > str(camps.loc[cid].planned_end_at)[:10]
        if bet in ("cold", "revive"):
            r = th[bet]
            if pos_rate < r["stop_positive_rate_pct"] or (week >= r["stop_check_week"] and proposals == 0):
                flag, why = "stop", (f"Positive reply rate {pos_rate}% is below {r['stop_positive_rate_pct']}%"
                                     if pos_rate < r["stop_positive_rate_pct"]
                                     else f"No proposals by week {r['stop_check_week']}")
            elif pos_rate >= r["scale_positive_rate_pct"] and per_1000 >= r["scale_proposals_per_1000"]:
                flag, why = "scale", (f"Positive reply rate {pos_rate}% ≥ {r['scale_positive_rate_pct']}% and "
                                      f"{per_1000} proposals per 1,000 attempts ≥ {r['scale_proposals_per_1000']}")
            else:
                flag, why = "change", f"Positive reply rate {pos_rate}% is between {r['stop_positive_rate_pct']}% and {r['scale_positive_rate_pct']}%"
        elif bet == "warm":
            r = th["warm"]
            iw = _intros_by_week(a, cid, r["change_weeks_below"])
            evidence["intros_per_week_recent"] = iw
            if iw[0] >= r["scale_intros_per_week"]:
                flag, why = "scale", f"{iw[0]} intros this week ≥ {r['scale_intros_per_week']}"
            elif all(x < r["scale_intros_per_week"] for x in iw):
                flag, why = "change", (f"Under {r['scale_intros_per_week']} intros a week for {r['change_weeks_below']} weeks "
                                       f"(this week {iw[0]}, then {', '.join(str(x) for x in iw[1:])} in the weeks before)")
            else:
                flag, why = "keep", (f"Intros a week recently: {', '.join(str(x) for x in iw)} (newest first); "
                                     "the deck's rule is never to stop the warm network")
        else:
            flag, why = "keep", "Inbound: take what comes, no active spend decision"
        caution = None
        if flag == "scale" and c["confirmed"] == 0 and proposals > 0:
            caution = f"Rule says scale, but {proposals} proposals have produced 0 confirmed partnerships. Check before adding budget."
        st = mg.status_at(cid, a, camps.loc[cid].planned_end_at)
        rule_flag, rule_reason = flag, why
        if st["explicit"] and st["status"] in ("stopped", "paused"):  # a team decision overrides the rule flag
            last = next((e for e in mg.campaign_events(cid) if e["status"] == st["status"] and e["effective_date"] <= a), None)
            flag, why, caution = st["status"], f"{st['status'].capitalize()} since {st['since']}" + (
                f": {last['rationale']}" if last and last.get("rationale") else ""), None
            ended = True
        out.append({"campaign_id": cid, "campaign": c["campaign"], "bet": bet, "bet_label": th["bet_labels"].get(bet, bet),
                    "flag": flag, "reason": why, "caution": caution, "evidence": evidence, "ended": ended,
                    "status": st["status"], "status_since": st["since"], "rule_flag": rule_flag, "rule_reason": rule_reason})
    return {"as_of": m.cutoff(a), "program_week": week, "campaigns": out, "evaluated_on": a,
            "source": "Thresholds from the strategy deck (data/thresholds.json)."}


# ------------------------------------------------------------------ suggestions (alerts)
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


def _sug(key, kind, severity, impact, title, detail, ask, task, owner=None, entity_ids=None, scope="team"):
    """A suggested action. `key` is stable for the same underlying issue (used for dedup / snooze / dismiss)."""
    task = {**task, "owner_name": task.get("owner_name", owner), "suggestion_key": key, "kind": kind,
            "entity_ids": entity_ids or [], "priority": severity}
    return {"key": key, "kind": kind, "severity": severity, "impact": round(float(impact), 2), "title": title,
            "detail": detail, "ask": ask, "owner": owner, "scope": scope, "entity_ids": entity_ids or [],
            "entity": ", ".join(entity_ids or []) or None, "task": task}


def alerts(as_of=None):
    """Rule-based suggestions, ranked by severity then impact. Each carries a ready-to-add task."""
    a = _asof(as_of)
    th = thresholds()
    due = (_d(a) + timedelta(days=3)).strftime("%Y-%m-%d")
    event_day = _d(_event().event_starts_at)
    start = _d(th["program_start"])
    t = m.targets_vs_actuals(a)
    cp = t.get("confirmed_partnerships")
    out = []

    if cp and _d(a) < event_day:  # pace vs pro-rata target
        frac = min(1, max(0, (_d(a) - start).days / max(1, (event_day - start).days)))
        expected = round(cp["goal"] * frac, 1)
        if cp["actual"] < expected:
            out.append(_sug("pace", "pace", "high", 100 + expected - cp["actual"],  # team-level: rank above owner items
                            f"Behind pace: {cp['actual']} confirmed vs {expected} expected by now",
                            f"Goal {cp['goal']} ({t['target_version']}); {cp['gap']} still needed with {t['days_to_event']} days to the event.",
                            "Which campaigns and deals can close the gap to our confirmed partnership target fastest?",
                            {"title": "Close the partnership gap: push the deals closest to confirming", "due_date": due,
                             "rationale": f"{cp['actual']} confirmed vs {expected} expected by {a} (goal {cp['goal']})."}))
    lc = last_confirmation(a)
    if lc and lc["days_since"] >= th["stall_days"] and cp and cp["gap"] > 0:
        out.append(_sug("drought", "drought", "high", 50 + lc["days_since"] / 7,
                        f"No new confirmations for {lc['days_since']} days",
                        f"Last partnership confirmed on {lc['date']}. {cp['gap']} more needed to reach the goal of {cp['goal']}.",
                        "Why have confirmations stopped, and which deals are closest to confirming?",
                        {"title": "Diagnose the confirmation stall and restart closing", "due_date": due,
                         "rationale": f"No confirmations since {lc['date']} ({lc['days_since']} days)."}))

    p = m.pipeline(a, stalled_days=th["stall_days"])
    stalled = [o for o in p["opportunities"] if o["stalled"]]
    owner_ids = dict(m.all_owners()[["owner_name", "owner_id"]].values)
    by_owner = {}
    for o in stalled:
        by_owner.setdefault(o["owner"], []).append(o)
    for owner, deals in by_owner.items():  # one suggestion per owner: maps 1:1 to an owned task
        deals = sorted(deals, key=lambda o: -o["days_in_stage"])
        val = sum(o["proposed_value_inr"] for o in deals)
        top = deals[:3]
        ids = [o["opportunity_id"] for o in deals]
        out.append(_sug(f"stalled:{owner_ids.get(owner, owner)}", "stalled", "high" if len(deals) >= 5 else "medium",
                        val / 1e5, f"{owner}: {len(deals)} deal{'s' if len(deals) > 1 else ''} stalled over {th['stall_days']} days (₹{val / 1e5:.1f} L)",
                        "Longest: " + "; ".join(f"{o['brand']} ({o['stage'].replace('_', ' ')}, {o['days_in_stage']} days)" for o in top),
                        f"Which of {owner}'s stalled deals should be escalated first, and what is blocking them?",
                        {"title": f"Unblock {owner.split()[0]}'s {len(deals)} stalled deal{'s' if len(deals) > 1 else ''}",
                         "due_date": due, "linked_entity": ", ".join(o["brand"] for o in top) + (" +more" if len(deals) > 3 else ""),
                         "rationale": f"Stalled > {th['stall_days']} days, ₹{val / 1e5:.1f} L proposed. Longest: "
                                      + ", ".join(f"{o['brand']} {o['days_in_stage']}d" for o in top)},
                        owner=owner, entity_ids=ids, scope="owner"))

    camp_owner = dict(m._q("SELECT sponsor_campaign_id, owner_name FROM campaigns_effective").values)
    for c in campaign_health(a)["campaigns"]:
        own = camp_owner.get(c["campaign_id"])
        if c["flag"] == "stop" and not c["ended"]:
            out.append(_sug(f"campaign_stop:{c['campaign_id']}", "campaign_stop", "medium", 2,
                            f"Stop or rework {c['campaign']}", c["reason"],
                            f"Should we stop {c['campaign']}? What does the data say?",
                            {"title": f"Decide: stop or rework {c['campaign']}", "due_date": due,
                             "linked_entity": c["campaign_id"], "rationale": c["reason"]},
                            owner=own, entity_ids=[c["campaign_id"]], scope="owner"))
        if c["caution"]:
            out.append(_sug(f"campaign_review:{c['campaign_id']}", "campaign_review", "medium", 1.5,
                            f"{c['campaign']}: proposals are not converting", c["caution"],
                            f"Why are {c['campaign']} proposals not converting into confirmed partnerships?",
                            {"title": f"Find out why {c['campaign']} proposals are not converting", "due_date": due,
                             "linked_entity": c["campaign_id"], "rationale": c["caution"]},
                            owner=own, entity_ids=[c["campaign_id"]], scope="owner"))

    h = _history(a)
    lat = m.latest_opportunities(a)
    if not h.empty and not lat.empty:
        was = set(h[h.stage == "partner_confirmed"].opportunity_id)
        for _, r in lat[lat.opportunity_id.isin(was) & lat.stage.isin(["lost", "withdrawn"])].iterrows():
            out.append(_sug(f"reversal:{r.opportunity_id}", "reversal", "low", 1,
                            f"{r.brand_name} was confirmed, then marked {r.stage}",
                            "A confirmed partnership reversed. Check whether its reported value was removed from plans.",
                            f"What happened with the {r.brand_name} partnership?",
                            {"title": f"Follow up on the reversed {r.brand_name} partnership", "due_date": due,
                             "linked_entity": r.opportunity_id, "rationale": f"Was partner_confirmed, now {r.stage}."},
                            owner=r.owner_name, entity_ids=[r.opportunity_id], scope="owner"))
    if _d(a) >= event_day:
        open_ids = [o["opportunity_id"] for o in p["opportunities"] if o["stage"] in OPEN_STAGES]
        if open_ids:
            out.append(_sug("event_over", "event_over", "low", 0.5,
                            f"The event is over with {len(open_ids)} deals still open",
                            "Close them out (lost, or roll over to next year) so next year's pipeline starts clean.",
                            "Which open deals should we roll over to next year's festival?",
                            {"title": "Close out or roll over the remaining open deals", "due_date": due,
                             "rationale": f"{len(open_ids)} deals still open after the event."}, entity_ids=open_ids))
    cash = cash_summary(a)
    if cash["tracking"]:
        late = cash["no_po_over_7d"]
        if late:
            owners_ = pd.Series([x["owner"] for x in late]).value_counts()
            out.append(_sug("no_po", "no_po", "high" if len(late) >= 3 else "medium", 10 + len(late),
                            f"{len(late)} confirmed partnership{'s' if len(late) > 1 else ''} with no PO after 7 days",
                            "Longest waiting: " + "; ".join(f"{x['brand']} ({x['days_since_confirmed']} days, {x['owner']})"
                                                           for x in sorted(late, key=lambda x: -x["days_since_confirmed"])[:3]),
                            "Which signed deals have no PO after 7 days, and how much cash is at risk?",
                            {"title": f"Chase POs for {len(late)} confirmed partnership{'s' if len(late) > 1 else ''}", "due_date": due,
                             "owner_name": owners_.index[0], "rationale": "Deck rule: PO raised within 7 days of signing. "
                                                                          + ", ".join(x["brand"] for x in late[:5])},
                            owner=owners_.index[0], entity_ids=[x["opportunity_id"] for x in late], scope="team"))
        od = [x for x in cash["deals"] if x["overdue"]]
        if od:
            amt = sum(x["confirmed_value_inr"] - x["collected_inr"] for x in od)
            out.append(_sug("payment_overdue", "payment_overdue", "high", 20 + amt / 1e5,
                            f"{len(od)} invoice{'s' if len(od) > 1 else ''} overdue (₹{amt / 1e5:.1f} L unpaid)",
                            "Overdue: " + "; ".join(f"{x['brand']} (due {x['due_date']})" for x in od[:3]),
                            "Which sponsor invoices are overdue and who should follow up?",
                            {"title": f"Follow up {len(od)} overdue sponsor invoice{'s' if len(od) > 1 else ''}", "due_date": due,
                             "rationale": f"₹{amt:,} unpaid past due date."},
                            entity_ids=[x["opportunity_id"] for x in od], scope="team"))

    # decision reviews: 14 days after a scale / change / stop decision, check whether it worked
    for ev in m._q("SELECT e.*, c.campaign_name, c.owner_name FROM campaign_events e JOIN campaigns_effective c "
                   "ON c.sponsor_campaign_id = e.campaign_id WHERE e.type = 'decision' AND e.effective_date <= ?",
                   ((_d(a) - timedelta(days=14)).strftime("%Y-%m-%d"),)).to_dict("records"):
        o = decision_outcome(ev, a)
        out.append(_sug(f"decision_review:{ev['id']}", "decision_review", "medium", 1.2,
                        f"Review: was the {ev['decision']} decision on {ev['campaign_name']} worth it?",
                        f"Decided {ev['effective_date']}. {o['summary']}",
                        f"Did our {ev['decision']} decision on {ev['campaign_name']} work? Compare before and after.",
                        {"title": f"Review the {ev['decision']} decision on {ev['campaign_name']}", "due_date": due,
                         "linked_entity": ev["campaign_id"], "rationale": f"{o['summary']} Decision rationale: {ev['rationale']}"},
                        owner=ev["owner_name"], entity_ids=[str(ev["id"])], scope="owner"))
    out.sort(key=lambda x: (SEVERITY_RANK[x["severity"]], -x["impact"]))
    return {"as_of": m.cutoff(a), "alerts": out}


def decision_outcome(ev, as_of=None):
    """What changed for the campaign between the decision's evidence snapshot and as_of."""
    a = _asof(as_of)
    snap = ev.get("evidence") or (json.loads(ev["evidence_json"]) if ev.get("evidence_json") else {}) or {}
    if a < ev["effective_date"]:
        return {"days": 0, "deltas": {}, "summary": "This decision is after the selected date."}
    perf = next((c for c in m.campaign_performance(a)["campaigns"] if c["campaign_id"] == ev["campaign_id"]), {})
    keys = [("confirmed", "confirmed", "confirmed"), ("qualified_brands", "qualified_brands", "qualified"),
            ("opportunities", "opportunities", "deals"), ("confirmed_value_inr", "confirmed_value_inr", "value")]
    deltas = {lbl: (perf.get(k1) or 0) - (snap.get(k2) or 0) for k1, k2, lbl in keys}
    days = (_d(a) - _d(ev["effective_date"])).days
    parts = [f"{'+' if v >= 0 else ''}{v:,} {lbl}" if lbl != "value" else f"{'+' if v >= 0 else '−'}₹{abs(v) / 1e5:.1f} L value"
             for lbl, v in deltas.items() if v]
    summary = f"In the {days} days since: " + (", ".join(parts) if parts else "no change in outcomes") + "."
    return {"days": days, "deltas": deltas, "summary": summary}


# ------------------------------------------------------------------ task evidence (closes the loop)
def task_evidence(task, as_of=None):
    """Re-check the condition a task was created for, against data as of `as_of`.
    Returns {state: open|partial|resolved|info, text} or None for free-form tasks."""
    a = _asof(as_of)
    kind, ids = task.get("kind"), task.get("entity_ids") or []
    th = thresholds()
    if kind == "stalled" and ids:
        pipe = {o["opportunity_id"]: o for o in m.pipeline(a, stalled_days=th["stall_days"])["opportunities"]}
        still = [pipe[i] for i in ids if i in pipe and pipe[i]["stalled"]]
        moved = [pipe[i] for i in ids if i in pipe and not pipe[i]["stalled"]]
        if not still:
            return {"state": "resolved", "text": f"All {len(ids)} deals moved: " + ", ".join(
                f"{o['brand']} now {o['stage'].replace('_', ' ')}" for o in moved[:2]) + ("…" if len(moved) > 2 else "")}
        if moved:
            return {"state": "partial", "text": f"{len(moved)} of {len(ids)} moved ({moved[0]['brand']} now "
                                                f"{moved[0]['stage'].replace('_', ' ')}); {len(still)} still stalled"}
        return {"state": "open", "text": f"Still stalled: {len(still)} of {len(ids)}, longest {max(o['days_in_stage'] for o in still)} days"}
    if kind in ("campaign_stop", "campaign_review") and ids:
        c = next((x for x in campaign_health(a)["campaigns"] if x["campaign_id"] == ids[0]), None)
        if not c:
            return None
        if kind == "campaign_review":
            done = c["evidence"]["confirmed"] > 0
            return {"state": "resolved" if done else "open",
                    "text": f"{c['evidence']['confirmed']} confirmed from {c['evidence']['proposals']} proposals"}
        return {"state": "resolved" if c["flag"] != "stop" or c["ended"] else "open",
                "text": f"Flag now {c['flag']}: {c['reason']}"}
    if kind == "pace":
        cp = m.targets_vs_actuals(a).get("confirmed_partnerships", {})
        if _d(a) >= _d(_event().event_starts_at):  # no "pace" after the event: report the final result instead
            met = cp.get("actual", 0) >= cp.get("goal", 0)
            return {"state": "resolved" if met else "info",
                    "text": f"Event over: {cp.get('actual')} of {cp.get('goal')} confirmed ({'goal met' if met else 'goal missed'})"}
        s = next((x for x in alerts(a)["alerts"] if x["key"] == "pace"), None)
        return {"state": "open" if s else "resolved",
                "text": (s["title"] if s else f"Back on pace: {cp.get('actual')} confirmed of {cp.get('goal')}")}
    if kind == "drought":
        lc = last_confirmation(a)
        if lc and lc["days_since"] < th["stall_days"]:
            return {"state": "resolved", "text": f"New confirmation on {lc['date']}"}
        return {"state": "open", "text": f"No confirmation for {lc['days_since'] if lc else '–'} days"}
    if kind == "event_over" and ids:
        open_now = [o for o in m.pipeline(a)["opportunities"] if o["opportunity_id"] in ids and o["stage"] in OPEN_STAGES]
        return {"state": "resolved" if not open_now else ("partial" if len(open_now) < len(ids) else "open"),
                "text": f"{len(open_now)} of {len(ids)} still open"}
    if kind == "reversal":
        return {"state": "info", "text": "Manual follow-up; nothing in the data marks this as resolved"}
    if kind in ("no_po", "payment_overdue") and ids:
        cash = {x["opportunity_id"]: x for x in cash_summary(a)["deals"]}
        if kind == "no_po":
            done = [i for i in ids if cash.get(i, {}).get("po_date")]
        else:
            done = [i for i in ids if cash.get(i) and not cash[i]["overdue"]]
        state = "resolved" if len(done) == len(ids) else "partial" if done else "open"
        what = "have a PO" if kind == "no_po" else "are paid or no longer overdue"
        return {"state": state, "text": f"{len(done)} of {len(ids)} {what}"}
    if kind == "decision_review" and ids:
        ev = m._q("SELECT * FROM campaign_events WHERE id = ?", (int(ids[0]),)).to_dict("records")
        if ev:
            return {"state": "info", "text": decision_outcome(ev[0], a)["summary"]}
    return None


def _visible(sug, states, tasks, as_of):
    """Hide a suggestion if it already has an active task, is snoozed, or was dismissed (unless it got worse)."""
    if any(t.get("suggestion_key") == sug["key"] and t["status"] != "done" for t in tasks):
        return False
    st = states.get(sug["key"])
    if not st:
        return True
    if st["state"] == "snoozed":
        return (st["until"] or "") <= _asof(as_of)
    if st["state"] == "dismissed":
        return sug["impact"] > (st["impact_at"] or 0) * 1.25  # resurface only if materially worse
    return True


def suggestion_states():
    df = m._nulls(m._q("SELECT * FROM suggestion_state"))
    return {r["key"]: r for r in df.to_dict("records")}


def set_suggestion_state(key, state, as_of=None, reason=None, impact=None, days=7):
    until = (_d(_asof(as_of)) + timedelta(days=days)).strftime("%Y-%m-%d") if state == "snoozed" else None
    with m._con() as con:
        if state == "active":
            con.execute("DELETE FROM suggestion_state WHERE key = ?", (key,))
        else:
            con.execute("INSERT OR REPLACE INTO suggestion_state (key, state, until, reason, impact_at, updated_at) "
                        "VALUES (?,?,?,?,?, datetime('now','localtime'))", (key, state, until, reason, impact))


def _owner_match(owner, item_owner, scope="owner"):
    return not owner or scope == "team" or item_owner == owner


def actions(as_of=None, owner=None):
    a = _asof(as_of)
    tasks = m.list_tasks()["tasks"]
    states = suggestion_states()
    all_s = alerts(a)["alerts"]
    visible = [x for x in all_s if _visible(x, states, tasks, a) and _owner_match(owner, x["owner"], x["scope"])]
    hidden = {"has_task": sum(1 for x in all_s if any(t.get("suggestion_key") == x["key"] and t["status"] != "done" for t in tasks)),
              "snoozed": sum(1 for x in all_s if states.get(x["key"], {}).get("state") == "snoozed" and not _visible(x, states, tasks, a)),
              "dismissed": sum(1 for x in all_s if states.get(x["key"], {}).get("state") == "dismissed" and not _visible(x, states, tasks, a))}
    out_tasks = []
    for t in tasks:
        if owner and t.get("owner_name") != owner:
            continue
        t = {**t, "evidence": task_evidence(t, a),
             "overdue": bool(t.get("due_date")) and t["status"] != "done" and t["due_date"] < a,
             "due_soon": bool(t.get("due_date")) and t["status"] != "done" and a <= t["due_date"] <= (_d(a) + timedelta(days=7)).strftime("%Y-%m-%d")}
        out_tasks.append(t)
    return {"as_of": a, "owner": owner, "suggestions": visible, "hidden": hidden, "tasks": out_tasks,
            "counts": {s: sum(1 for t in out_tasks if t["status"] == s) for s in m.TASK_STATUSES}}


def verdict(as_of=None):
    """One-line status, rule-based (no LLM), consistent with the suggestions."""
    a = _asof(as_of)
    t = m.targets_vs_actuals(a)
    cp = t.get("confirmed_partnerships")
    ev = _event()
    if not cp:
        return {"tone": "neutral", "text": "No targets are set for this date."}
    if _d(a) >= _d(ev.event_starts_at):
        open_n = m.funnel(a)["open_pipeline_count"]
        tone = "good" if cp["actual"] >= cp["goal"] else "behind"
        return {"tone": tone, "text": f"The event is over: {cp['actual']} of {cp['goal']} partnerships confirmed "
                                      f"({cp['pct_of_goal']}%), with {open_n} deals still open."}
    pr = projection(a)
    proj = pr.get("weighted", {}).get("confirmed")
    if cp["gap"] <= 0:
        return {"tone": "good", "text": f"Goal reached: {cp['actual']} of {cp['goal']} partnerships confirmed, {t['days_to_event']} days to the event."}
    behind = any(x["key"] == "pace" for x in alerts(a)["alerts"])
    weeks = max(1, round(t["days_to_event"] / 7))
    lead = "Behind pace" if behind else "On pace"
    return {"tone": "behind" if behind else "good",
            "text": f"{lead}: {cp['actual']} of {cp['goal']} confirmed. We need about {cp['gap'] / weeks:.1f} a week for the next "
                    f"{weeks} week{'s' if weeks > 1 else ''}; the projection says {proj} by the event."}


def today(as_of=None, owner=None):
    a = _asof(as_of)
    act = actions(a, owner)
    t = m.targets_vs_actuals(a)
    pr = projection(a)
    series = weekly_series(a)
    lat = m.latest_opportunities(a)
    confirmed = (lat[lat.stage == "partner_confirmed"][["opportunity_id", "brand_name"]].to_dict("records")
                 if not lat.empty else [])
    mine = [x for x in act["tasks"] if x["status"] != "done"]
    mine.sort(key=lambda x: (not x["overdue"], x.get("due_date") or "9999"))
    team = act if not owner else actions(a, None)  # tab dots count team-wide open suggestions
    by_kind = {}
    for x in team["suggestions"]:
        by_kind[x["kind"]] = by_kind.get(x["kind"], 0) + 1
    return {"as_of": a, "owner": owner, "verdict": verdict(a),
            "kpis": {"confirmed": t.get("confirmed_partnerships"), "qualified": t.get("qualified_brands"),
                     "projected": pr.get("weighted", {}).get("confirmed") if pr["status"] == "projecting" else None,
                     "final_at_event": pr.get("confirmed_at_event"), "goal": pr.get("goal"),
                     "spark_confirmed": [p["confirmed"] for p in series], "spark_qualified": [p["qualified"] for p in series]},
            "do_next": act["suggestions"][:3], "suggestion_count": len(act["suggestions"]),
            "tasks": [x for x in mine if x["overdue"] or x["due_soon"]][:6] or mine[:4],
            "open_tasks": len(mine), "overdue": sum(1 for x in mine if x["overdue"]),
            "confirmed_list": confirmed, "suggestions_by_kind": by_kind}


# ------------------------------------------------------------------ dashboard bundle
def dashboard(as_of=None):
    a = _asof(as_of)
    ev = _event()
    f = m.funnel(a)
    t = m.targets_vs_actuals(a)
    pr = projection(a)
    pipe = m.pipeline(a, stalled_days=thresholds()["stall_days"])
    open_ = [o for o in pipe["opportunities"] if o["stage"] in OPEN_STAGES]
    health = {h["campaign_id"]: h for h in campaign_health(a)["campaigns"]}
    budgets = {b["campaign_id"]: b for b in budget_summary(a)["campaigns"]}
    camps = []
    for c in m.campaign_performance(a)["campaigns"]:
        camps.append({**c, "health": health.get(c["campaign_id"]), "budget": budgets.get(c["campaign_id"])})
    by_stage = {}
    for o in open_:
        s = by_stage.setdefault(o["stage"], {"stage": o["stage"], "deals": 0, "proposed_inr": 0, "stalled": 0})
        s["deals"] += 1
        s["proposed_inr"] += o["proposed_value_inr"]
        s["stalled"] += int(o["stalled"])
    owners = m.owner_performance(a)["owners"]
    for ow in owners:
        ow["stalled"] = sum(1 for o in open_ if o["stalled"] and o["owner"] == ow["owner"])
    return {
        "as_of": a, "event": {"name": ev.event_name, "starts_at": ev.event_starts_at,
                              "days_to_event": (_d(ev.event_starts_at) - _d(a)).days},
        "program_week": program_week(a),
        "kpis": {"confirmed": t.get("confirmed_partnerships"), "qualified": t.get("qualified_brands"),
                 "confirmed_value_inr": f["confirmed_value_inr"], "open_pipeline_inr": f["open_pipeline_proposed_inr"],
                 "open_deals": f["open_pipeline_count"], "target_version": t.get("target_version"),
                 "weighted_pipeline_inr": (pr.get("weighted", {}).get("value_inr", f["confirmed_value_inr"])
                                           - f["confirmed_value_inr"]) if pr["status"] == "projecting" else None},
        "series": weekly_series(a), "last_confirmation": last_confirmation(a), "projection": pr,
        "funnel": funnel_steps(a), "campaigns": camps, "alerts": alerts(a)["alerts"],
        "pipeline": {"by_stage": [by_stage[s] for s in OPEN_STAGES if s in by_stage],
                     "stalled": [o for o in open_ if o["stalled"]][:25], "stall_days": pipe["stalled_threshold_days"]},
        "budget": budget_summary(a), "owners": owners, "thresholds": thresholds(), "cash": cash_summary(a),
    }


def campaign_list(as_of=None, owner=None):
    """Rows for the Campaigns page, attention first."""
    a = _asof(as_of)
    health = {h["campaign_id"]: h for h in campaign_health(a)["campaigns"]}
    budgets = {b["campaign_id"]: b for b in budget_summary(a)["campaigns"]}
    meta = m._q("SELECT * FROM campaigns_effective").set_index("sponsor_campaign_id")
    tasks = m.list_tasks()["tasks"]
    rows = []
    for c in m.campaign_performance(a)["campaigns"]:
        cid = c["campaign_id"]
        mt = meta.loc[cid]
        if owner and mt.owner_name != owner:
            continue
        h = health.get(cid, {})
        open_t = [t for t in tasks if t["status"] != "done" and (t.get("linked_entity") == cid or cid in (t.get("entity_ids") or []))]
        goal = {"confirmed": None if pd.isna(mt.goal_confirmed) else int(mt.goal_confirmed),
                "qualified": None if pd.isna(mt.goal_qualified) else int(mt.goal_qualified)}
        behind = goal["confirmed"] is not None and c["confirmed"] < goal["confirmed"]
        attention = (2 if h.get("flag") == "stop" else 0) + (1 if h.get("caution") else 0) + (1 if behind else 0)
        rows.append({**c, "owner": mt.owner_name, "planned_start_at": str(mt.planned_start_at)[:10],
                     "planned_end_at": str(mt.planned_end_at)[:10], "is_user_created": bool(mt.is_user_created),
                     "goal": goal, "health": h, "budget": budgets.get(cid), "open_tasks": len(open_t), "attention": attention})
    rows.sort(key=lambda r: (-r["attention"], r["status_rank"] if "status_rank" in r else 0, r["campaign"]))
    return {"as_of": a, "campaigns": rows}


def campaign_detail(campaign_id, as_of=None):
    a = _asof(as_of)
    perf = next((c for c in m.campaign_performance(a)["campaigns"] if c["campaign_id"] == campaign_id), None)
    if not perf:
        return {"error": f"No campaign {campaign_id}"}
    meta = m._q("SELECT * FROM campaigns_effective WHERE sponsor_campaign_id=?", (campaign_id,)).iloc[0].to_dict()
    return {"as_of": a, "campaign": meta, "performance": perf, "funnel": funnel_steps(a, campaign_id),
            "series": weekly_series(a, campaign_id),
            "health": next(h for h in campaign_health(a)["campaigns"] if h["campaign_id"] == campaign_id),
            "budget": next((b for b in budget_summary(a)["campaigns"] if b["campaign_id"] == campaign_id), None),
            "deals": [o for o in m.pipeline(a)["opportunities"] if o["originating_campaign"] == perf["campaign"]],
            "events": [{**e, "outcome": decision_outcome(e, a) if e["type"] == "decision" else None,
                        "future": e["effective_date"] > a} for e in mg.campaign_events(campaign_id)],
            "tasks": [t for t in actions(a)["tasks"] if t.get("linked_entity") == campaign_id
                      or campaign_id in (t.get("entity_ids") or [])
                      or (t.get("kind") == "decision_review" and any(str(e["id"]) in (t.get("entity_ids") or [])
                                                                    for e in mg.campaign_events(campaign_id)))]}
