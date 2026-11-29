"""Grounding analysis of an answer against the tool trace that produced it.

- trace_numbers(): every number in the answer -> the tool field it came from (or 'derived' / unmatched)
- badge():         Grounded / Includes judgement / Partly untraced / Data can't answer / Not from data
- charts():        chart specs built from tool results (no extra LLM calls)
- followups():     suggested next questions from a rule table keyed on tools used
- diff_sources():  which traced values changed between an old answer and its re-run
"""
import re

MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
NUM = re.compile(
    r"(?<![\w./])(?<!\w-)(?P<cur>₹\s?|INR\s?|Rs\.?\s?)?(?P<num>\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(?P<dec>\d+))?"
    r"(?P<unit>\s?%|\s?(?:L|lakh|lakhs|lac|Cr|crore|K|k)\b)?", re.I)
ABSTAIN = re.compile(r"(cannot|can't|unable|not (available|recorded|tracked|in the data)|does(?:n't| not) (contain|include|"
                     r"track|have)|do(?:n't| not) have (access|data)|no (data|record|field)|insufficient)", re.I)
JUDGEMENT = re.compile(r"\b(recommend|suggest|should|consider|scale|stop|assumption|judg(e)?ment|likely|probably)\b", re.I)


def _flatten(obj, path=""):
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        yield path, float(obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _flatten(v, f"{path}.{k}" if path else str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:300]):
            yield from _flatten(v, f"{path}[{i}]")


def _label(path, result):
    """Human label for a path like campaigns[1].confirmed_value_inr -> 'Warm Partner Introductions · confirmed_value_inr'."""
    m = re.match(r"(\w+)\[(\d+)\]\.(.+)", path)
    if m and isinstance(result.get(m.group(1)), list):
        row = result[m.group(1)][int(m.group(2))]
        name = next((row.get(k) for k in ("campaign", "owner", "brand", "opportunity_id", "as_of") if row.get(k)), None)
        if name:
            return f"{name} · {m.group(3)}"
    return path.replace("rows[0].", "")


def _pool(trace):
    pool = []
    for i, t in enumerate(trace):
        res = t["result"] if isinstance(t["result"], dict) else {"value": t["result"]}
        for path, v in _flatten(res):
            pool.append({"value": v, "tool": t["tool"], "path": path, "label": _label(path, res),
                         "as_of": str(res.get("as_of", ""))[:10], "step": i})
    return pool


def _skip(text, mt):
    s, e = mt.span()
    after, before = text[e:e + 12].lower(), text[max(0, s - 12):s].lower()
    raw = mt.group("num")
    if re.match(r"^-\d|^:\d", text[e:e + 2]):                      # 2025-04-20, 10:00
        return True
    if re.match(rf"^\s*(?:[–\-]\s*\d{{1,2}}\s*)?{MONTHS}", after) or re.search(rf"{MONTHS}\s*$", before):  # 20 April / 12–13 April / April 20
        return True
    if not mt.group("cur") and not mt.group("unit") and re.fullmatch(r"20[12]\d", raw):  # a year
        return True
    line_start = text.rfind("\n", 0, s) + 1
    if text[line_start:s].strip() == "" and re.match(r"^\.\s", text[e:e + 2]):  # "1. " list marker
        return True
    return False


def _candidates(mt):
    v = float(mt.group("num").replace(",", "") + ("." + mt.group("dec") if mt.group("dec") else ""))
    unit = (mt.group("unit") or "").strip().lower()
    mult = {"l": 1e5, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "cr": 1e7, "crore": 1e7, "k": 1e3}.get(unit)
    dec = len(mt.group("dec") or "")
    return v, ([v * mult] if mult else [v]), dec, unit


def _close(a, b, dec):
    """Compare magnitudes: answers often drop the sign ('4 more needed' for gap = -4, '8 days ago' for -8)."""
    a, b = abs(a), abs(b)
    tol = max(0.5 * 10 ** -dec + 1e-9, b * 0.002)
    return abs(a - b) <= tol


def _best(c, vals, dec):
    hits = [p for p in vals if _close(c, p["value"], dec)]
    # prefer top-level fields over nested rows / history lists (e.g. 'goal' over 'all_target_versions[1]...')
    return min(hits, key=lambda p: (p["path"].count("["), len(p["path"]))) if hits else None


def trace_numbers(answer, trace):
    vals = [p for p in _pool(trace) if abs(p["value"]) < 1e12]
    spans = []
    for mt in NUM.finditer(answer):
        if _skip(answer, mt):
            continue
        shown, cands, dec, unit = _candidates(mt)
        src = None
        for c in cands:
            src = _best(c, vals, dec)
            if not src and dec and not unit:  # '22.4' may be lakhs written without a unit
                src = _best(c, [dict(p, value=p["value"] / 1e5) for p in vals if abs(p["value"]) >= 1e5], dec)
            if src:
                break
        spans.append({"start": mt.start(), "end": mt.end(), "text": mt.group(0), "value": cands[0],
                      "dec": dec, "kind": "traced" if src else "untraced", "source": src})
    # Second pass: an untraced figure that is an exact (to shown precision) difference / ratio / share of two
    # figures the answer itself cites counts as 'derived'. Small pool => no spurious matches.
    cited = [s["source"]["value"] for s in spans if s["kind"] == "traced"]
    for s in spans:
        if s["kind"] != "untraced":
            continue
        if s["value"] in (0, 1):
            s["kind"] = "trivial"
            continue
        tol = 0.5 * 10 ** -s["dec"] + 1e-9
        for a in cited:
            for b in cited:
                if b and a != b and any(abs(s["value"] - x) <= tol for x in (a - b, a + b, a / b * 100, a / b)):
                    s["kind"], s["source"] = "derived", {"label": f"calculated from {a:,.0f} and {b:,.0f}"}
                    break
            if s["kind"] == "derived":
                break
    return spans


def badge(answer, trace, spans):
    tools = {t["tool"] for t in trace}
    untraced = [s for s in spans if s["kind"] == "untraced"]
    if not trace:
        return {"level": "none", "label": "Not from data", "detail": "No data tools were used for this reply."}
    if "data_limits" in tools or (ABSTAIN.search(answer) and len(spans) <= 2):
        return {"level": "limit", "label": "Data can't fully answer",
                "detail": "The answer relies on what the dataset does not contain."}
    if untraced:
        return {"level": "warn", "label": f"{len(untraced)} number(s) not traced",
                "detail": "Some figures could not be matched to a tool result. Verify before acting."}
    if JUDGEMENT.search(answer):
        return {"level": "judgement", "label": "Grounded + judgement",
                "detail": f"All {len(spans)} figures trace to data; recommendations are interpretation."}
    return {"level": "grounded", "label": "Grounded",
            "detail": f"All {len(spans)} figures trace to live tool results."}


def charts(trace):
    out, seen = [], set()
    for t in reversed(trace):
        r, tool = t["result"], t["tool"]
        if tool in seen or not isinstance(r, dict) or "error" in r:
            continue
        seen.add(tool)
        if tool == "get_campaign_performance" and r.get("campaigns"):
            out.append({"kind": "bar", "title": "Confirmed value by campaign (₹)", "x": "campaign",
                        "series": [{"key": "confirmed_value_inr", "label": "Confirmed ₹"},
                                   {"key": "open_pipeline_inr", "label": "Open pipeline ₹"}],
                        "data": r["campaigns"], "as_of": r.get("as_of", "")[:10]})
        elif tool == "get_funnel" and "outreach_attempts" in r:
            steps = [("Attempts", "outreach_attempts"), ("Replied", "replied_attempts"),
                     ("Positive", "positive_reply_attempts"), ("Meetings", "meetings_held"),
                     ("Qualified brands", "qualified_brands"), ("Opportunities", "opportunities_total"),
                     ("Confirmed", "confirmed_partnerships")]
            out.append({"kind": "funnel", "title": "Sponsor funnel", "x": "stage",
                        "series": [{"key": "count", "label": "Count"}],
                        "data": [{"stage": a, "count": r[b]} for a, b in steps], "as_of": r.get("as_of", "")[:10]})
        elif tool == "get_trend" and r.get("cumulative_weekly_snapshots"):
            out.append({"kind": "line", "title": f"{r['metric']} (weekly, cumulative)", "x": "as_of",
                        "series": [{"key": r["metric"], "label": r["metric"]}], "data": r["cumulative_weekly_snapshots"]})
        elif tool == "get_owner_performance" and r.get("owners"):
            out.append({"kind": "bar", "title": "Confirmed value by owner (₹)", "x": "owner",
                        "series": [{"key": "confirmed_value_inr", "label": "Confirmed ₹"}], "data": r["owners"],
                        "as_of": r.get("as_of", "")[:10]})
        elif tool == "get_targets_vs_actuals" and "confirmed_partnerships" in r:
            out.append({"kind": "progress", "title": f"Progress vs {r.get('target_version')}", "data": [
                {"label": "Confirmed partnerships", **r["confirmed_partnerships"]},
                {"label": "Qualified brands", **r["qualified_brands"]}], "as_of": r.get("as_of", "")[:10]})
        elif tool == "get_pipeline" and r.get("opportunities"):
            by = {}
            for o in r["opportunities"]:
                d = by.setdefault(o["stage"], {"stage": o["stage"], "deals": 0, "stalled": 0})
                d["deals"] += 1
                d["stalled"] += int(bool(o.get("stalled")))
            out.append({"kind": "bar", "title": "Deals by stage (stalled highlighted)", "x": "stage",
                        "series": [{"key": "deals", "label": "Deals"}, {"key": "stalled", "label": "Stalled"}],
                        "data": list(by.values()), "as_of": r.get("as_of", "")[:10]})
    return out[:2]


FOLLOWUPS = {
    "get_targets_vs_actuals": ["Which campaigns should we scale to close the gap?", "Which deals are stalled right now?"],
    "get_campaign_performance": ["Why is the top campaign outperforming the others?",
                                 "Which campaigns should we stop or change?"],
    "get_pipeline": ["Create a task to chase the stalled deals", "Which owner has the most stalled deals?"],
    "get_funnel": ["Where is the biggest drop-off in the funnel?", "How did the funnel look on 31 March?"],
    "get_owner_performance": ["Who needs help unblocking their pipeline?"],
    "get_trend": ["When did confirmations start accelerating?"],
    "data_limits": ["What can the data tell me instead?"],
    "get_campaign_health": ["Create a task for the campaign we should stop", "Why does the rule conflict with the data?"],
    "get_projection": ["What would it take to hit the target?", "How accurate has this projection been?"],
    "get_alerts": ["Create a task for the top alert", "Which stalled deals should we escalate first?"],
    "get_campaign_detail": ["What changed since our last decision on this campaign?"],
    "get_recent_changes": ["How did those changes affect our pace?"],
    "get_cash_status": ["Which signed deals have no PO after 7 days?", "Create a task to chase overdue invoices"],
    "get_budget_summary": ["Which campaign gives the most confirmed value per rupee?"],
    "get_brand_detail": ["Create a follow-up task for this brand"],
    "run_readonly_sql": ["How are we pacing against target?"],
}
DEFAULT_FOLLOWUPS = ["How are we pacing against target?", "Which campaigns are underperforming?",
                     "Which deals are stalled?"]


def followups(question, trace):
    out = []
    for t in trace:
        out += FOLLOWUPS.get(t["tool"], [])
    out += DEFAULT_FOLLOWUPS
    q = question.lower().strip()
    seen, res = set(), []
    for f in out:
        if f.lower() not in seen and f.lower() != q:
            seen.add(f.lower())
            res.append(f)
    return res[:3]


def diff_sources(old_payload, new_trace):
    """Compare values at the same tool/path between the old answer's traced numbers and the new trace."""
    new = {(p["tool"], p["path"]): p for p in _pool(new_trace)}
    changes = []
    for s in old_payload.get("provenance", []):
        src = s.get("source") or {}
        key = (src.get("tool"), src.get("path"))
        if key in new and abs(new[key]["value"] - src["value"]) > 1e-9:
            changes.append({"label": src["label"], "old": src["value"], "new": new[key]["value"]})
    uniq = {c["label"]: c for c in changes}
    return list(uniq.values())


def analyse(question, answer, trace):
    spans = trace_numbers(answer, trace)
    return {"provenance": spans, "badge": badge(answer, trace, spans), "charts": charts(trace),
            "followups": followups(question, trace)}
