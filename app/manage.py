"""Campaign & deal management: every write goes through here.

Rules:
- Deals: never overwrite. A move/edit APPENDS a full-state opp_history version (like the source system),
  effective on the selected as-of date, and never back-dated before the deal's latest version.
- Campaigns: settings overlay + an event log (status / decision / budget / owner / dates / goal).
  Status is time-aware: status_at(campaign, date) reads the latest status event on or before the date.
- Every write records a change_log row (who, what, old -> new, effective date).
"""
import json
import sqlite3
import uuid
from datetime import datetime, timedelta

import metrics as m

STATUSES = ("active", "paused", "stopped", "completed")
DECISIONS = ("scale", "change", "stop", "keep")
LOST_REASONS = ("no budget this year", "chose another event", "no response", "timing", "not a fit", "other")


class ManageError(ValueError):
    """A validation error with a message meant for the user."""


def _con():
    import db
    return db.connect(m.DB)


def _coverage():
    ev = m._q("SELECT history_start, history_end FROM event").iloc[0]
    return ev.history_start[:10], ev.history_end[:10]


def _check_date(d):
    try:
        datetime.strptime(d[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        raise ManageError("Effective date must be YYYY-MM-DD.")
    lo, hi = _coverage()
    if not lo <= d[:10] <= hi:
        raise ManageError(f"Effective date must be within the data period ({lo} to {hi}).")
    return d[:10]


def record_change(con, entity_type, entity_id, field, old, new, effective_date, actor=None, note=None, ref=None):
    con.execute("INSERT INTO change_log (entity_type, entity_id, field, old, new, note, ref, effective_date, actor) "
                "VALUES (?,?,?,?,?,?,?,?,?)", (entity_type, entity_id, field, None if old is None else str(old),
                                                None if new is None else str(new), note, ref, effective_date, actor))


def record_change_standalone(entity_type, entity_id, field, old, new, actor=None, note=None):
    from datetime import date
    with _con() as con:
        record_change(con, entity_type, entity_id, field, old, new, date.today().isoformat(), actor, note)


def recent_changes(since=None, limit=50):
    sql = "SELECT * FROM change_log" + (" WHERE created_at > ?" if since else "") + " ORDER BY id DESC LIMIT ?"
    return m._nulls(m._q(sql, ((since, limit) if since else (limit,)))).to_dict("records")


# ------------------------------------------------------------------ deals
def _latest_version(con, oid):
    r = con.execute("SELECT * FROM opp_history WHERE opportunity_id = ? ORDER BY effective_at DESC, history_id DESC LIMIT 1",
                    (oid,)).fetchone()
    if not r:
        raise ManageError(f"No deal with id {oid}.")
    return dict(r)


def _effective_ts(latest_ts, date):
    """End-of-business timestamp on `date`; if the deal already changed later that day, go one minute after."""
    ts = f"{date} 18:00:00"
    if latest_ts[:10] == date and latest_ts >= ts:
        ts = (datetime.strptime(latest_ts[:19], "%Y-%m-%d %H:%M:%S") + timedelta(minutes=1)).strftime("%Y-%m-%d %H:%M:%S")
    return ts


def _append_version(con, last, effective_date, actor, **changes):
    date = _check_date(effective_date)
    if date < last["effective_at"][:10]:
        raise ManageError(f"{last['brand_name']} last changed on {last['effective_at'][:10]}; "
                          f"choose {last['effective_at'][:10]} or later as the effective date.")
    row = {**last, **changes, "effective_at": _effective_ts(last["effective_at"], date),
           "history_id": f"OHUI{uuid.uuid4().hex[:8]}"}
    if row["stage"] != "partner_confirmed":
        row["confirmed_value_inr"] = 0
    cols = ["opportunity_name", "brand_name", "stage", "proposed_value_inr", "confirmed_value_inr", "owner_name",
            "effective_at", "history_id", "opportunity_id", "brand_id", "owner_id"]
    con.execute(f"INSERT INTO opp_history ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [row[c] for c in cols])
    return row


def move_deal(oid, stage, effective_date, confirmed_value=None, reason=None, actor=None):
    if stage not in m.STAGE_ORDER:
        raise ManageError(f"Stage must be one of {', '.join(m.STAGE_ORDER)}.")
    with _con() as con:
        last = _latest_version(con, oid)
        if last["stage"] == stage:
            raise ManageError(f"{last['brand_name']} is already in {stage.replace('_', ' ')}.")
        extra = {}
        if stage == "partner_confirmed":
            v = int(confirmed_value if confirmed_value is not None else last["proposed_value_inr"] or 0)
            if v < 0:
                raise ManageError("Confirmed value cannot be negative.")
            extra["confirmed_value_inr"] = v
        if stage in ("lost", "withdrawn") and not reason:
            raise ManageError("Give a reason when marking a deal lost or withdrawn.")
        row = _append_version(con, last, effective_date, actor, stage=stage, **extra)
        record_change(con, "deal", oid, "stage", last["stage"], stage, row["effective_at"][:10], actor,
                      note=reason or (f"confirmed value ₹{extra['confirmed_value_inr']:,}" if extra else None), ref=row["history_id"])
    return {"opportunity_id": oid, "brand": last["brand_name"], "from": last["stage"], "to": stage,
            "effective_at": row["effective_at"], "history_id": row["history_id"]}


def update_deal(oid, effective_date, proposed_value=None, owner_name=None, actor=None):
    with _con() as con:
        last = _latest_version(con, oid)
        changes = {}
        if proposed_value is not None:
            if int(proposed_value) < 0:
                raise ManageError("Proposed value cannot be negative.")
            changes["proposed_value_inr"] = int(proposed_value)
        if owner_name:
            own = con.execute("SELECT owner_id FROM (SELECT owner_id, owner_name FROM brands UNION SELECT owner_id, owner_name "
                              "FROM opp_history) WHERE owner_name = ?", (owner_name,)).fetchone()
            if not own:
                raise ManageError(f"Unknown owner {owner_name}.")
            changes.update(owner_name=owner_name, owner_id=own[0])
        if not changes:
            raise ManageError("Nothing to change.")
        row = _append_version(con, last, effective_date, actor, **changes)
        for f, v in changes.items():
            if f != "owner_id":
                record_change(con, "deal", oid, f, last[f], v, row["effective_at"][:10], actor, ref=row["history_id"])
    return {"opportunity_id": oid, "changed": [k for k in changes if k != "owner_id"], "history_id": row["history_id"]}


def undo_deal(oid, actor=None, window_minutes=10):
    """Remove the most recent app-created version of a deal if it was made in the last few minutes."""
    with _con() as con:
        ch = con.execute("SELECT * FROM change_log WHERE entity_type='deal' AND entity_id=? AND ref LIKE 'OHUI%' "
                         "AND note IS NOT 'undone' ORDER BY id DESC LIMIT 1", (oid,)).fetchone()
        if not ch:
            raise ManageError("There is no recent change to undo for this deal.")
        age = datetime.now() - datetime.strptime(ch["created_at"], "%Y-%m-%d %H:%M:%S")
        if age > timedelta(minutes=window_minutes):
            raise ManageError("Undo is only available for a few minutes after a change. Move the deal back instead.")
        latest = _latest_version(con, oid)
        if latest["history_id"] != ch["ref"]:
            raise ManageError("The deal changed again since; move it back instead.")
        con.execute("DELETE FROM opp_history WHERE history_id = ?", (ch["ref"],))
        con.execute("UPDATE change_log SET note = 'undone' WHERE ref = ?", (ch["ref"],))
        record_change(con, "deal", oid, "undo", ch["new"], ch["old"], ch["effective_date"], actor, ref=ch["ref"])
    return {"opportunity_id": oid, "restored": ch["old"]}


def create_deal(brand_id, campaign_id, proposed_value, effective_date, support_type="cash", contact_id=None, actor=None):
    date = _check_date(effective_date)
    with _con() as con:
        b = con.execute("SELECT * FROM brands WHERE brand_id = ?", (brand_id,)).fetchone()
        c = con.execute("SELECT * FROM campaigns_effective WHERE sponsor_campaign_id = ?", (campaign_id,)).fetchone()
        if not b:
            raise ManageError(f"No brand with id {brand_id}.")
        if not c:
            raise ManageError(f"No campaign with id {campaign_id}.")
        if support_type not in ("cash", "in_kind"):
            raise ManageError("Support type must be cash or in_kind.")
        contact = con.execute("SELECT * FROM contacts WHERE " + ("contact_id = ?" if contact_id else "brand_id = ? LIMIT 1"),
                              (contact_id or brand_id,)).fetchone()
        n = con.execute("SELECT COUNT(*) FROM opportunities WHERE opportunity_id LIKE 'OU%'").fetchone()[0] + 1
        oid = f"OU{n:03d}"
        name = f"{b['brand_name']} festival partnership" + (f" ({n})" if con.execute(
            "SELECT 1 FROM opportunities WHERE brand_id = ?", (brand_id,)).fetchone() else "")
        ts = f"{date} 18:00:00"
        con.execute("INSERT INTO opportunities (opportunity_name, brand_name, primary_contact_name, originating_campaign_name, "
                    "support_type, created_at, opportunity_id, brand_id, primary_contact_id, sponsor_campaign_id) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)", (name, b["brand_name"], contact["contact_name"] if contact else None,
                                                     c["campaign_name"], support_type, ts, oid, brand_id,
                                                     contact["contact_id"] if contact else None, campaign_id))
        hid = f"OHUI{uuid.uuid4().hex[:8]}"
        con.execute("INSERT INTO opp_history (opportunity_name, brand_name, stage, proposed_value_inr, confirmed_value_inr, "
                    "owner_name, effective_at, history_id, opportunity_id, brand_id, owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (name, b["brand_name"], "prospecting", int(proposed_value), 0, b["owner_name"], ts, hid, oid, brand_id, b["owner_id"]))
        record_change(con, "deal", oid, "created", None, "prospecting", date, actor, note=f"₹{int(proposed_value):,} via {c['campaign_name']}", ref=hid)
    return {"opportunity_id": oid, "name": name}


def deal_timeline(oid):
    """Stage versions + outreach + brand qualification, merged chronologically."""
    with _con() as con:
        last = _latest_version(con, oid)
    vers = m._nulls(m._q("SELECT stage, proposed_value_inr, confirmed_value_inr, owner_name, effective_at, history_id "
                         "FROM opp_history WHERE opportunity_id = ? ORDER BY effective_at", (oid,))).to_dict("records")
    ix = m._nulls(m._q("SELECT event_type, outcome, contact_name, campaign_name, occurred_at FROM interactions "
                       "WHERE brand_id = ? ORDER BY occurred_at", (last["brand_id"],))).to_dict("records")
    q = m._nulls(m._q("SELECT qualification_status, reason, effective_at FROM qualification WHERE brand_id = ? "
                      "ORDER BY effective_at", (last["brand_id"],))).to_dict("records")
    notes = {r["ref"]: r for r in recent_changes(limit=500) if r.get("ref")}
    items = [{"at": v["effective_at"], "type": "stage", "stage": v["stage"], "value": v["proposed_value_inr"],
              "confirmed": v["confirmed_value_inr"], "owner": v["owner_name"], "by_app": str(v["history_id"]).startswith("OHUI"),
              "note": (notes.get(v["history_id"]) or {}).get("note")} for v in vers]
    items += [{"at": r["occurred_at"], "type": "outreach", "event": r["event_type"], "outcome": r["outcome"],
               "contact": r["contact_name"], "campaign": r["campaign_name"]} for r in ix]
    items += [{"at": r["effective_at"], "type": "qualification", "status": r["qualification_status"], "reason": r["reason"]} for r in q]
    cols = m._nulls(m._q("SELECT * FROM collections WHERE opportunity_id = ? ORDER BY event_date, id", (oid,))).to_dict("records")
    items += [{"at": f"{c['event_date']} 23:00:00", "type": "cash", "status": c["status"], "amount": c["amount_inr"],
               "due": c["due_date"], "simulated": c["source"] == "simulated", "note": c["note"]} for c in cols]
    items.sort(key=lambda x: x["at"])
    return {"opportunity_id": oid, "brand_id": last["brand_id"], "brand": last["brand_name"], "items": items}


# ------------------------------------------------------------------ cash collection (team-entered or simulated)
COLLECTION_STATUSES = ("po_raised", "invoiced", "paid", "written_off")


def _confirmation(con, oid, as_of):
    """(first date the deal was partner_confirmed, confirmed value) as of `as_of`, or (None, 0) if not confirmed then."""
    rows = con.execute("SELECT stage, confirmed_value_inr, effective_at FROM opp_history WHERE opportunity_id = ? "
                       "AND effective_at <= ? ORDER BY effective_at, history_id", (oid, m.cutoff(as_of))).fetchall()
    if not rows or rows[-1]["stage"] != "partner_confirmed":
        return None, 0
    first = next(r["effective_at"][:10] for r in rows if r["stage"] == "partner_confirmed")
    return first, int(rows[-1]["confirmed_value_inr"] or 0)


def collection_state(con, oid, as_of):
    rows = con.execute("SELECT * FROM collections WHERE opportunity_id = ? AND event_date <= ? ORDER BY event_date, id",
                       (oid, as_of[:10])).fetchall()
    st = {"po_date": None, "invoice_amount": None, "invoice_date": None, "due_date": None, "paid": 0,
          "written_off": False, "last_paid_date": None, "events": len(rows), "simulated": any(r["source"] == "simulated" for r in rows)}
    for r in rows:
        if r["status"] == "po_raised" and not st["po_date"]:
            st["po_date"] = r["event_date"]
        elif r["status"] == "invoiced":
            st.update(invoice_amount=r["amount_inr"], invoice_date=r["event_date"], due_date=r["due_date"])
        elif r["status"] == "paid":
            st["paid"] += int(r["amount_inr"] or 0)
            st["last_paid_date"] = r["event_date"]
        elif r["status"] == "written_off":
            st["written_off"] = True
    return st


def record_collection(oid, status, event_date, amount_inr=None, due_date=None, note=None, actor=None, source="team"):
    """Record a PO, invoice, payment or write-off for a CONFIRMED deal (append-only)."""
    if status not in COLLECTION_STATUSES:
        raise ManageError(f"Status must be one of {', '.join(COLLECTION_STATUSES)}.")
    date = _check_date(event_date)
    with _con() as con:
        last = _latest_version(con, oid)
        first, value = _confirmation(con, oid, date)
        if not first:
            raise ManageError(f"{last['brand_name']} is not a confirmed partnership on {date}; cash can only be recorded for confirmed deals.")
        if date < first:
            raise ManageError(f"{last['brand_name']} was confirmed on {first}; choose {first} or later.")
        st = collection_state(con, oid, "9999-12-31")
        if st["written_off"]:
            raise ManageError(f"{last['brand_name']} was written off; nothing more can be recorded.")
        amt = None
        if status in ("invoiced", "paid"):
            amt = int(amount_inr if amount_inr is not None else (value - st["paid"] if status == "paid" else value))
            if amt <= 0:
                raise ManageError("Amount must be more than zero.")
            if status == "invoiced" and amt > value:
                raise ManageError(f"The invoice ({amt:,}) cannot exceed the confirmed value (₹{value:,}).")
            if status == "paid" and st["paid"] + amt > value:
                raise ManageError(f"That would collect ₹{st['paid'] + amt:,}, more than the confirmed value (₹{value:,}).")
        if status == "invoiced" and due_date:
            _check_date(due_date) if due_date <= _coverage()[1] else None
            if due_date[:10] < date:
                raise ManageError("The due date must be on or after the invoice date.")
        if status == "po_raised" and st["po_date"]:
            raise ManageError(f"A PO was already recorded for {last['brand_name']} on {st['po_date']}.")
        cur = con.execute("INSERT INTO collections (opportunity_id, status, amount_inr, event_date, due_date, note, source, actor) "
                          "VALUES (?,?,?,?,?,?,?,?)", (oid, status, amt, date, (due_date or None) and due_date[:10], note, source, actor))
        record_change(con, "cash", oid, status, None, amt if amt is not None else status, date, actor,
                      note=(note or ("simulated sample" if source == "simulated" else None)), ref=f"COL{cur.lastrowid}")
    return {"opportunity_id": oid, "brand": last["brand_name"], "status": status, "amount_inr": amt, "event_date": date}


def load_sample_collections(seed="risa"):
    """Fill a clearly labelled SIMULATED collections scenario for confirmed deals (assumed lags, deterministic).
    PO 3-15 days after confirmation; invoice 2 days after PO, due in 30 days; payment 10-40 days after the invoice.
    Only events on or before the end of the data period are written."""
    import hashlib
    clear_sample_collections()
    end = _coverage()[1]
    lat = m.latest_opportunities(end)
    conf = lat[lat.stage == "partner_confirmed"]
    n = 0
    for _, r in conf.iterrows():
        h = int(hashlib.sha1(f"{seed}{r.opportunity_id}".encode()).hexdigest(), 16)
        with _con() as con:
            first, value = _confirmation(con, r.opportunity_id, end)
        if not first or not value:
            continue
        d0 = datetime.strptime(first, "%Y-%m-%d")
        po = d0 + timedelta(days=3 + h % 13)
        inv = po + timedelta(days=2)
        pay = inv + timedelta(days=10 + (h // 13) % 31)
        steps = [("po_raised", po, None, None), ("invoiced", inv, value, inv + timedelta(days=30)),
                 ("paid", pay, value if (h // 7) % 4 else value // 2, None)]  # ~1 in 4 pays half first
        for status, d, amt, due in steps:
            if d.strftime("%Y-%m-%d") > end:
                break
            record_collection(r.opportunity_id, status, d.strftime("%Y-%m-%d"), amt,
                              due.strftime("%Y-%m-%d") if due else None, actor="Simulation", source="simulated")
            n += 1
    return {"events": n, "deals": int(len(conf)), "simulated": True}


def clear_sample_collections():
    with _con() as con:
        k = con.execute("DELETE FROM collections WHERE source = 'simulated'").rowcount
        con.execute("DELETE FROM change_log WHERE entity_type = 'cash' AND note = 'simulated sample'")
    return {"removed": k}


# ------------------------------------------------------------------ campaigns
def status_events(campaign_id):
    return m._q("SELECT effective_date, status, created_at FROM campaign_events WHERE campaign_id = ? AND status IS NOT NULL "
                "ORDER BY effective_date, id", (campaign_id,)).to_dict("records")


def status_at(campaign_id, as_of, planned_end=None):
    """Explicit status from the event log on/before as_of; otherwise active, or completed after the planned end."""
    evs = [e for e in status_events(campaign_id) if e["effective_date"] <= as_of[:10]]
    if evs:
        return {"status": evs[-1]["status"], "since": evs[-1]["effective_date"], "explicit": True}
    if planned_end and as_of[:10] > str(planned_end)[:10]:
        return {"status": "completed", "since": str(planned_end)[:10], "explicit": False}
    return {"status": "active", "since": None, "explicit": False}


def active_days(campaign_id, start, end, as_of):
    """Days the campaign was active (not paused/stopped) inside its planned window, up to as_of."""
    s, e = datetime.strptime(start[:10], "%Y-%m-%d"), datetime.strptime(end[:10], "%Y-%m-%d")
    stop = min(e, datetime.strptime(as_of[:10], "%Y-%m-%d"))
    evs = status_events(campaign_id)
    days, d = 0, s
    while d <= stop:
        st = "active"
        for ev in evs:
            if ev["effective_date"] <= d.strftime("%Y-%m-%d"):
                st = ev["status"]
        days += st == "active"
        d += timedelta(days=1)
    return days


def _event(con, campaign_id, type_, effective_date, actor, decision=None, status=None, rationale=None,
           before=None, after=None, evidence=None):
    cur = con.execute("INSERT INTO campaign_events (campaign_id, type, decision, status, rationale, before_json, after_json, "
                      "evidence_json, effective_date, actor) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (campaign_id, type_, decision, status, rationale, json.dumps(before) if before else None,
                       json.dumps(after) if after else None, json.dumps(evidence) if evidence else None, effective_date, actor))
    return cur.lastrowid


def _campaign(con, cid):
    c = con.execute("SELECT * FROM campaigns_effective WHERE sponsor_campaign_id = ?", (cid,)).fetchone()
    if not c:
        raise ManageError(f"No campaign with id {cid}.")
    return dict(c)


def update_campaign(cid, effective_date, actor=None, rationale=None, status=None, owner_name=None, planned_start_at=None,
                    planned_end_at=None, goal_confirmed=None, goal_qualified=None, budget_inr=None, budget_basis=None):
    date = _check_date(effective_date)
    changed = []
    with _con() as con:
        c = _campaign(con, cid)
        if status is not None:
            if status not in STATUSES:
                raise ManageError(f"Status must be one of {', '.join(STATUSES)}.")
            cur = status_at(cid, date, c["planned_end_at"])["status"]
            if status != cur:
                _event(con, cid, "status", date, actor, status=status, rationale=rationale, before={"status": cur}, after={"status": status})
                record_change(con, "campaign", cid, "status", cur, status, date, actor, note=rationale)
                changed.append("status")
        settings = {}
        if owner_name:
            own = con.execute("SELECT owner_id FROM (SELECT owner_id, owner_name FROM brands UNION SELECT owner_id, owner_name "
                              "FROM opp_history UNION SELECT owner_id, owner_name FROM campaigns) WHERE owner_name = ?",
                              (owner_name,)).fetchone()
            if not own:
                raise ManageError(f"Unknown owner {owner_name}.")
            if owner_name != c["owner_name"]:
                settings.update(owner_name=owner_name, owner_id=own[0])
        for f, v in (("planned_start_at", planned_start_at), ("planned_end_at", planned_end_at)):
            if v:
                _check_date(v)
                if v[:10] != str(c[f])[:10]:
                    settings[f] = f"{v[:10]} {'09:00:00' if f == 'planned_start_at' else '18:00:00'}"
        for f, v in (("goal_confirmed", goal_confirmed), ("goal_qualified", goal_qualified)):
            if v is not None:
                if int(v) < 0:
                    raise ManageError("Goals cannot be negative.")
                if int(v) != (c[f] or None):
                    settings[f] = int(v)
        start = settings.get("planned_start_at", c["planned_start_at"])
        end = settings.get("planned_end_at", c["planned_end_at"])
        if str(start)[:10] > str(end)[:10]:
            raise ManageError("The planned end date must be after the start date.")
        if settings:
            con.execute("INSERT OR IGNORE INTO campaign_settings (sponsor_campaign_id) VALUES (?)", (cid,))
            con.execute(f"UPDATE campaign_settings SET {', '.join(f'{k} = ?' for k in settings)}, "
                        "updated_at = datetime('now','localtime') WHERE sponsor_campaign_id = ?", (*settings.values(), cid))
            for f, v in settings.items():
                if f == "owner_id":
                    continue
                kind = "owner" if f == "owner_name" else "dates" if "planned" in f else "goal"
                _event(con, cid, kind, date, actor, rationale=rationale, before={f: c.get(f)}, after={f: v})
                record_change(con, "campaign", cid, f, c.get(f), v, date, actor, note=rationale)
                changed.append(f)
        if budget_inr is not None or budget_basis:
            b = con.execute("SELECT * FROM campaign_budgets WHERE sponsor_campaign_id = ?", (cid,)).fetchone()
            old = dict(b) if b else {"budget_inr": None, "basis": None}
            new_b = int(budget_inr) if budget_inr is not None else old["budget_inr"]
            if new_b is not None and new_b < 0:
                raise ManageError("Budget cannot be negative.")
            if new_b != old["budget_inr"] or (budget_basis and budget_basis != old["basis"]):
                con.execute("INSERT INTO campaign_budgets (sponsor_campaign_id, budget_inr, planned_spend_inr, basis) VALUES (?,?,?,?) "
                            "ON CONFLICT(sponsor_campaign_id) DO UPDATE SET budget_inr = excluded.budget_inr, "
                            "planned_spend_inr = MIN(campaign_budgets.planned_spend_inr, excluded.budget_inr) "
                            "  + MAX(0, excluded.budget_inr - campaign_budgets.budget_inr), "
                            "basis = COALESCE(?, campaign_budgets.basis), updated_at = datetime('now','localtime')",
                            (cid, new_b, new_b, budget_basis or old.get("basis"), budget_basis))
                _event(con, cid, "budget", date, actor, rationale=rationale, before={"budget_inr": old["budget_inr"]}, after={"budget_inr": new_b})
                record_change(con, "campaign", cid, "budget_inr", old["budget_inr"], new_b, date, actor, note=rationale)
                changed.append("budget_inr")
    if not changed:
        raise ManageError("Nothing changed.")
    return {"campaign_id": cid, "changed": changed}


def record_decision(cid, decision, rationale, effective_date, actor=None, new_budget=None, review_task=True, review_days=14):
    """A scale / change / stop / keep decision with an evidence snapshot. Stop also stops the campaign;
    scale may raise the budget. Optionally creates a review task linked to the decision."""
    import analytics as A
    if decision not in DECISIONS:
        raise ManageError(f"Decision must be one of {', '.join(DECISIONS)}.")
    if not rationale or len(rationale.strip()) < 3:
        raise ManageError("Write a short reason for the decision.")
    date = _check_date(effective_date)
    h = next((x for x in A.campaign_health(date)["campaigns"] if x["campaign_id"] == cid), None)
    if not h:
        raise ManageError(f"No campaign with id {cid}.")
    perf = next(x for x in m.campaign_performance(date)["campaigns"] if x["campaign_id"] == cid)
    bud = next((b for b in A.budget_summary(date)["campaigns"] if b["campaign_id"] == cid), {})
    evidence = {"as_of": date, "rule_flag": h["flag"], "rule_reason": h["reason"], "caution": h.get("caution"),
                "positive_rate_pct": perf["positive_rate_pct"], "attempts": perf["attempts"],
                "qualified_brands": perf["qualified_brands"], "opportunities": perf["opportunities"],
                "confirmed": perf["confirmed"], "confirmed_value_inr": perf["confirmed_value_inr"],
                "spent_to_date_inr": bud.get("spent_to_date_inr"), "budget_inr": bud.get("budget_inr")}
    with _con() as con:
        c = _campaign(con, cid)
        eid = _event(con, cid, "decision", date, actor, decision=decision, rationale=rationale.strip(), evidence=evidence)
        record_change(con, "campaign", cid, "decision", h["flag"], decision, date, actor, note=rationale.strip(), ref=str(eid))
    effects = []
    if decision == "stop":
        update_campaign(cid, date, actor, rationale=f"Decision: stop. {rationale}", status="stopped")
        effects.append("status set to stopped")
    if decision == "scale" and new_budget is not None and bud.get("budget_inr") != int(new_budget):
        update_campaign(cid, date, actor, rationale=f"Decision: scale. {rationale}", budget_inr=int(new_budget))
        effects.append(f"budget ₹{bud.get('budget_inr', 0):,} → ₹{int(new_budget):,}")
    task_id = None
    if review_task:
        due = (datetime.strptime(date, "%Y-%m-%d") + timedelta(days=review_days)).strftime("%Y-%m-%d")
        r = m.create_task(f"Review the {decision} decision on {c['campaign_name']}", owner_name=c["owner_name"], due_date=due,
                          linked_entity=cid, rationale=f"Decided on {date}: {rationale.strip()}",
                          suggestion_key=f"decision_review:{eid}", kind="decision_review", entity_ids=[str(eid)], priority="medium")
        task_id = r["created_task_id"]
        effects.append(f"review task due {due}")
    return {"event_id": eid, "campaign_id": cid, "decision": decision, "effects": effects, "review_task_id": task_id}


def create_campaign(name, channel, owner_name, planned_start_at, planned_end_at, effective_date, objective="", audience="",
                    budget_inr=0, budget_basis="", goal_confirmed=None, goal_qualified=None, actor=None):
    if not name or len(name.strip()) < 3:
        raise ManageError("Give the campaign a name.")
    if channel not in ("email", "linkedin", "introduction", "web_inbound", "event", "other"):
        raise ManageError("Channel must be email, linkedin, introduction, web_inbound, event or other.")
    date = _check_date(effective_date)
    for d in (planned_start_at, planned_end_at):
        datetime.strptime(d[:10], "%Y-%m-%d")
    if planned_start_at[:10] > planned_end_at[:10]:
        raise ManageError("The planned end date must be after the start date.")
    with _con() as con:
        own = con.execute("SELECT owner_id FROM (SELECT owner_id, owner_name FROM brands UNION SELECT owner_id, owner_name "
                          "FROM opp_history) WHERE owner_name = ?", (owner_name,)).fetchone()
        if not own:
            raise ManageError(f"Unknown owner {owner_name}.")
        if con.execute("SELECT 1 FROM campaigns WHERE lower(campaign_name) = lower(?)", (name.strip(),)).fetchone():
            raise ManageError("A campaign with that name already exists.")
        n = con.execute("SELECT COUNT(*) FROM user_campaigns").fetchone()[0] + 1
        cid = f"SCU{n:02d}"
        row = (name.strip(), channel, objective, audience, owner_name, own[0], f"{planned_start_at[:10]} 09:00:00",
               f"{planned_end_at[:10]} 18:00:00", f"{date} 09:00:00")
        con.execute("INSERT INTO user_campaigns (campaign_name, channel, objective, audience, owner_name, owner_id, "
                    "planned_start_at, planned_end_at, created_at, sponsor_campaign_id) VALUES (?,?,?,?,?,?,?,?,?,?)", (*row, cid))
        con.execute("INSERT INTO campaigns (campaign_name, channel, objective, audience, owner_name, owner_id, planned_start_at, "
                    "planned_end_at, created_at, sponsor_campaign_id) VALUES (?,?,?,?,?,?,?,?,?,?)", (*row, cid))
        con.execute("INSERT OR REPLACE INTO campaign_budgets (sponsor_campaign_id, budget_inr, planned_spend_inr, basis) VALUES (?,?,?,?)",
                    (cid, int(budget_inr or 0), int(budget_inr or 0), budget_basis or "Set when the campaign was created"))
        if goal_confirmed is not None or goal_qualified is not None:
            con.execute("INSERT INTO campaign_settings (sponsor_campaign_id, goal_confirmed, goal_qualified) VALUES (?,?,?)",
                        (cid, goal_confirmed, goal_qualified))
        _event(con, cid, "created", date, actor, rationale=objective, after={"name": name.strip(), "channel": channel})
        record_change(con, "campaign", cid, "created", None, name.strip(), date, actor)
    import analytics as A
    th = A.thresholds()
    if cid not in th["bets"]:  # classify the new campaign's bet by channel so health rules apply
        th["bets"][cid] = {"email": "cold", "linkedin": "cold", "introduction": "warm", "web_inbound": "inbound"}.get(channel, "cold")
        A.save_thresholds(th)
    return {"campaign_id": cid}


def campaign_events(cid):
    rows = m._nulls(m._q("SELECT * FROM campaign_events WHERE campaign_id = ? ORDER BY effective_date DESC, id DESC", (cid,))).to_dict("records")
    for r in rows:
        for k in ("before_json", "after_json", "evidence_json"):
            r[k.replace("_json", "")] = json.loads(r.pop(k)) if r.get(k) else None
    return rows


# ------------------------------------------------------------------ demo workspace (sample team activity)
def _demo_state():
    r = m._q("SELECT value FROM app_settings WHERE key = 'demo_workspace'")
    return json.loads(r.value[0]) if len(r) else None


def demo_workspace_status():
    st = _demo_state()
    return {"loaded": bool(st), "tasks": len(st["task_ids"]) if st else 0, "decisions": len(st["event_ids"]) if st else 0}


def load_demo_workspace():
    """Fill the empty areas with realistic SAMPLE team activity so a first-time viewer sees a working product:
    a task board across To do / In progress / Done (several tied to real data so they re-check themselves),
    three past campaign decisions with evidence snapshots, and per-campaign goals. Everything is tagged
    source='demo' / recorded in app_settings so remove_demo_workspace() can undo it exactly."""
    import analytics as A
    remove_demo_workspace()
    plan_date = "2025-03-15"  # the revised-plan day: suggestions at that date are real, entity ids exist
    sug = {x["key"]: x for x in A.alerts(plan_date)["alerts"]}
    with _con() as con:
        ev0 = con.execute("SELECT COALESCE(MAX(id), 0) FROM campaign_events").fetchone()[0]
        cl0 = con.execute("SELECT COALESCE(MAX(id), 0) FROM change_log").fetchone()[0]
    task_ids = []

    def task(title, owner, due, status, rationale=None, linked=None, key=None, kind=None, ids=None, prio=None):
        r = m.create_task(title, owner, due, linked, rationale, suggestion_key=key, kind=kind, entity_ids=ids, priority=prio, status=status)
        with _con() as c:
            c.execute("UPDATE tasks SET source = 'demo' WHERE task_id = ?", (r["created_task_id"],))
        task_ids.append(r["created_task_id"])

    def from_sug(key, owner, due, status):
        s = sug.get(key)
        if not s:
            return
        t = s["task"]
        task(t["title"], owner, due, status, t.get("rationale"), t.get("linked_entity"), key, s["kind"], s["entity_ids"], s["severity"])

    from_sug("pace", "Riya Kapoor", "2025-04-18", "in_progress")
    from_sug("stalled:T05", "Nisha Rao", "2025-04-17", "in_progress")
    from_sug("stalled:T03", "Meera Iyer", "2025-04-22", "todo")
    from_sug("stalled:T01", "Riya Kapoor", "2025-04-24", "todo")
    from_sug("campaign_review:SC01", "Kabir Shah", "2025-04-25", "todo")
    from_sug("campaign_review:SC06", "Kabir Shah", "2025-04-10", "done")
    task("Send the revised sponsorship deck to Evergreen Living", "Riya Kapoor", "2025-04-08", "done",
         "They asked for the creator-activation option before negotiating.")
    task("Update the CRM with the revised target plan (55 qualified / 28 confirmed)", "Kabir Shah", "2025-03-17", "done")
    task("Draft the renewal pitch for last year's sponsors", "Meera Iyer", "2025-04-21", "in_progress",
         "Renew and revive: eight renewals and ten open leads were planned for the first three weeks.")
    task("Collect POs and invoices for the confirmed partnerships", "Riya Kapoor", "2025-04-23", "todo",
         "Deck rule: a PO within 7 days of signing. Record each one on the Deals board.")
    task("Prepare the post-event sponsor report", "Nisha Rao", "2025-04-28", "todo",
         "Footfall, sponsor activations and a thank-you note for every confirmed partner.")

    # past decisions (not 'stop': stopping would change a campaign's status) + goals
    budget_before = {}
    decisions = [
        ("SC02", "keep", "2025-03-10", "Riya Kapoor", None,
         "Warm introductions are our best channel: 8 of 9 introductions are confirmed. The deck says never stop the warm network."),
        ("SC05", "scale", "2025-03-12", "Nisha Rao", 18000,
         "Creator referrals confirm at about 40%: raise the gifting budget to reach more referrers."),
        ("SC03", "change", "2025-03-18", "Riya Kapoor", None,
         "LinkedIn replies well (about 26% positive) but none has confirmed yet: halve the sends and target partnership leads only."),
    ]
    with _con() as c:
        for cid, *_ in decisions:
            b = c.execute("SELECT budget_inr, planned_spend_inr FROM campaign_budgets WHERE sponsor_campaign_id = ?", (cid,)).fetchone()
            budget_before[cid] = [b["budget_inr"], b["planned_spend_inr"]] if b else None
    for cid, decision, date, who, new_budget, why in decisions:
        record_decision(cid, decision, why, date, actor=who, new_budget=new_budget, review_task=False)

    goals = {"SC01": 3, "SC02": 10, "SC03": 3, "SC04": 8, "SC05": 10, "SC06": 3}
    goals_before = {}
    with _con() as c:
        for cid, g in goals.items():
            row = c.execute("SELECT goal_confirmed FROM campaign_settings WHERE sponsor_campaign_id = ?", (cid,)).fetchone()
            goals_before[cid] = "absent" if row is None else row["goal_confirmed"]
            c.execute("INSERT OR IGNORE INTO campaign_settings (sponsor_campaign_id) VALUES (?)", (cid,))
            c.execute("UPDATE campaign_settings SET goal_confirmed = ?, updated_at = datetime('now','localtime') WHERE sponsor_campaign_id = ?", (g, cid))
        ev_ids = [r[0] for r in c.execute("SELECT id FROM campaign_events WHERE id > ?", (ev0,)).fetchall()]
        cl_ids = [r[0] for r in c.execute("SELECT id FROM change_log WHERE id > ?", (cl0,)).fetchall()]
        state = {"task_ids": task_ids, "event_ids": ev_ids, "change_ids": cl_ids, "budget_before": budget_before, "goals_before": goals_before}
        c.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", ("demo_workspace", json.dumps(state)))
    return demo_workspace_status()


def remove_demo_workspace():
    st = _demo_state()
    if not st:
        return {"loaded": False, "tasks": 0, "decisions": 0}
    with _con() as c:
        for tid in st["task_ids"]:
            c.execute("DELETE FROM tasks WHERE task_id = ?", (tid,))
        for eid in st["event_ids"]:
            c.execute("DELETE FROM campaign_events WHERE id = ?", (eid,))
        for lid in st["change_ids"]:
            c.execute("DELETE FROM change_log WHERE id = ?", (lid,))
        for cid, b in st["budget_before"].items():
            if b:
                c.execute("UPDATE campaign_budgets SET budget_inr = ?, planned_spend_inr = ? WHERE sponsor_campaign_id = ?", (b[0], b[1], cid))
        for cid, g in st["goals_before"].items():
            if g == "absent":
                c.execute("DELETE FROM campaign_settings WHERE sponsor_campaign_id = ?", (cid,))
            else:
                c.execute("UPDATE campaign_settings SET goal_confirmed = ? WHERE sponsor_campaign_id = ?", (g, cid))
        c.execute("DELETE FROM app_settings WHERE key = 'demo_workspace'")
        c.execute("DELETE FROM suggestion_state")
    return demo_workspace_status()


# ------------------------------------------------------------------ resets
def reset(full=False):
    """Data reset restores the source dataset (deal edits and app-created deals are removed).
    Campaign management (settings, app campaigns, decisions, budgets) is kept unless full=True. Tasks and chats are kept."""
    from ingest import MANAGE_TABLES, ensure_budgets, ingest
    if full:
        with _con() as con:
            for t in MANAGE_TABLES:
                con.execute(f"DELETE FROM {t}")
            con.execute("DELETE FROM campaign_budgets")
            con.execute("DELETE FROM app_settings WHERE key = 'demo_workspace'")
    ingest(db_path=m.DB, verbose=False)
    if full:
        ensure_budgets(m.DB)
        import analytics as A
        th = A.thresholds()
        if any(k.startswith("SCU") for k in th["bets"]):  # forget bet types of app-created campaigns
            th["bets"] = {k: v for k, v in th["bets"].items() if not k.startswith("SCU")}
            A.save_thresholds(th)
    return {"ok": True, "full": full}
