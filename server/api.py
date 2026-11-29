"""FastAPI backend for the AI Growth Analyst UI.

Run (dev):  .venv/bin/uvicorn server.api:app --reload --port 8000
Prod:       build web/ (npm run build) and the same server serves web/dist at '/'.
"""
import json
import queue
import sqlite3
import sys
import threading
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "server"))
import analytics as A  # noqa: E402
import db  # noqa: E402
import datasets as ds  # noqa: E402
import manage as mg  # noqa: E402
import metrics as m  # noqa: E402
import provenance as pv  # noqa: E402
import store  # noqa: E402
from chat import MODELS, Analyst, RateLimited, api_keys  # noqa: E402

if not db.table_exists("opp_history"):  # first run (empty SQLite file or empty Postgres database)
    from ingest import ingest
    ingest(db_path=m.DB, verbose=False)
store.ensure_tables()

app = FastAPI(title="Sponsorship AI Growth Analyst")


@app.exception_handler(ds.DatasetError)
def _dataset_error(_req, exc):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(mg.ManageError)
def _manage_error(_req, exc):  # validation problems become a clear 400 the UI can show as-is
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ---------------------------------------------------------------- chat (SSE)
class ChatIn(BaseModel):
    message: str
    conversation_id: str | None = None
    as_of: str = m.DEFAULT_AS_OF
    rerun_of: int | None = None  # message id of an earlier answer to re-run against current data


def _sse(event):
    # allow_nan=False would raise; instead scrub any stray NaN/inf so the browser's JSON.parse never fails
    return f"data: {json.dumps(_clean(event), default=str)}\n\n"


def _clean(o):
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    return o


def _run_chat(body: ChatIn, q: queue.Queue):
    try:
        cid = body.conversation_id
        if not cid or store.get_history(cid) is None:
            cid = store.create_conversation(body.message)
        q.put({"type": "conversation", "id": cid})
        old = store.get_message(body.rerun_of) if body.rerun_of else None

        bot = Analyst()
        bot.load_history(store.get_history(cid))
        version = store.data_version()
        user_mid = store.add_message(cid, "user", body.message, {"as_of": body.as_of, "rerun_of": body.rerun_of})
        q.put({"type": "user_saved", "message_id": user_mid})
        try:
            ans, trace, pending = bot.ask(body.message, as_of=body.as_of, on_event=q.put)
        except RateLimited as e:
            payload = {"kind": "rate_limited", "wait": e.wait, "daily": e.daily, "question": body.message,
                       "as_of": body.as_of}
            mid = store.add_message(cid, "assistant", e.user_message(), payload)
            q.put({"type": "rate_limited", "message_id": mid, "text": e.user_message(), **payload})
            return
        store.save_history(cid, bot.history_json())
        analysis = pv.analyse(body.message, ans, trace)
        payload = {"kind": "answer", "steps": trace, "model": bot.last_model, "data_version": version,
                   "as_of": body.as_of, "question": body.message,
                   "proposals": [{**p, "status": "pending"} for p in pending], **analysis}
        if old:
            payload["rerun_of"] = old["id"]
            payload["changes"] = pv.diff_sources(old["payload"], trace)
        mid = store.add_message(cid, "assistant", ans, payload)
        q.put({"type": "answer", "message_id": mid, "text": ans, **payload})
    except Exception as e:  # never leave the client hanging
        q.put({"type": "error", "text": f"{type(e).__name__}: {str(e)[:300]}"})
    finally:
        q.put({"type": "done"})


@app.post("/api/chat")
def chat(body: ChatIn):
    q: queue.Queue = queue.Queue()
    threading.Thread(target=_run_chat, args=(body, q), daemon=True).start()

    def stream():
        while True:
            ev = q.get()
            if ev.get("type") == "step_done":  # keep the stream light: preview only, full result is in the answer
                ev = {**ev, "result": _preview(ev.get("result"))}
            yield _sse(ev)
            if ev.get("type") == "done":
                break

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _preview(result):
    if isinstance(result, dict):
        for k in ("rows", "campaigns", "owners", "opportunities", "cumulative_weekly_snapshots"):
            if isinstance(result.get(k), list):
                return {"rows": len(result[k])}
        return {k: v for k, v in list(result.items())[:6] if not isinstance(v, (list, dict))}
    return {}


# ---------------------------------------------------------------- conversations
@app.get("/api/conversations")
def conversations():
    return store.list_conversations()


@app.get("/api/conversations/{cid}")
def conversation(cid: str):
    if store.get_history(cid) is None:
        raise HTTPException(404, "Conversation not found")
    return {"id": cid, "messages": store.list_messages(cid), "data_version": store.data_version()}


@app.delete("/api/conversations/{cid}")
def delete_conversation(cid: str):
    store.delete_conversation(cid)
    return {"ok": True}


# ---------------------------------------------------------------- tasks
class TaskIn(BaseModel):
    title: str
    owner_name: str | None = None
    due_date: str | None = None
    linked_entity: str | None = None
    rationale: str | None = None
    suggestion_key: str | None = None
    kind: str | None = None
    entity_ids: list[str] | None = None
    priority: str | None = None
    message_id: int | None = None  # confirming a chatbot proposal
    proposal_index: int | None = None


@app.get("/api/tasks")
def tasks():
    return m.list_tasks()["tasks"]


@app.post("/api/tasks")
def create_task(t: TaskIn, as_of: str = m.DEFAULT_AS_OF):
    if t.suggestion_key and not t.kind:  # chat-proposed task tied to a suggestion: inherit kind + entities for evidence
        s = next((x for x in A.alerts(as_of)["alerts"] if x["key"] == t.suggestion_key), None)
        if s:
            t.kind, t.entity_ids, t.priority = s["kind"], s["entity_ids"], t.priority or s["severity"]
    r = m.create_task(t.title, t.owner_name, t.due_date, t.linked_entity, t.rationale,
                      suggestion_key=t.suggestion_key, kind=t.kind, entity_ids=t.entity_ids, priority=t.priority)
    if t.message_id is not None and t.proposal_index is not None:
        _set_proposal(t.message_id, t.proposal_index, {"status": "confirmed", "task_id": r["created_task_id"],
                                                       **t.model_dump(exclude={"message_id", "proposal_index"})})
    return {"task_id": r["created_task_id"]}


class TaskPatch(BaseModel):
    status: str | None = None
    title: str | None = None
    owner_name: str | None = None
    due_date: str | None = None


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, p: TaskPatch):
    return m.update_task(task_id, **p.model_dump())


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    with db.connect(m.DB) as c:
        c.execute("DELETE FROM tasks WHERE task_id = ?", (task_id,))
    return {"ok": True}


# ---------------------------------------------------------------- today + actions
def _j(o):
    return json.loads(json.dumps(_clean(o), default=str))


@app.get("/api/today")
def today(as_of: str = m.DEFAULT_AS_OF, owner: str | None = None):
    return {**_j(A.today(as_of, owner or None)), "data_version": store.data_version()}


@app.get("/api/actions")
def actions(as_of: str = m.DEFAULT_AS_OF, owner: str | None = None):
    return {**_j(A.actions(as_of, owner or None)), "data_version": store.data_version()}


class SuggestionIn(BaseModel):
    as_of: str = m.DEFAULT_AS_OF
    reason: str | None = None
    overrides: dict | None = None  # edited task fields when accepting


def _find_suggestion(key, as_of):
    s = next((x for x in A.alerts(as_of)["alerts"] if x["key"] == key), None)
    if not s:
        raise HTTPException(404, "That suggestion no longer applies at this date.")
    return s


@app.post("/api/suggestions/{key}/accept")
def accept_suggestion(key: str, body: SuggestionIn):
    s = _find_suggestion(key, body.as_of)
    t = {**s["task"], **{k: v for k, v in (body.overrides or {}).items() if v not in (None, "")}}
    r = m.create_task(t["title"], t.get("owner_name"), t.get("due_date"), t.get("linked_entity"), t.get("rationale"),
                      suggestion_key=key, kind=s["kind"], entity_ids=s["entity_ids"], priority=s["severity"])
    A.set_suggestion_state(key, "active")
    return {"task_id": r["created_task_id"]}


@app.post("/api/suggestions/{key}/snooze")
def snooze_suggestion(key: str, body: SuggestionIn):
    s = _find_suggestion(key, body.as_of)
    A.set_suggestion_state(key, "snoozed", body.as_of, body.reason, s["impact"])
    return {"ok": True}


@app.post("/api/suggestions/{key}/dismiss")
def dismiss_suggestion(key: str, body: SuggestionIn):
    s = _find_suggestion(key, body.as_of)
    A.set_suggestion_state(key, "dismissed", body.as_of, body.reason, s["impact"])
    return {"ok": True}


@app.post("/api/suggestions/{key}/restore")
def restore_suggestion(key: str):
    A.set_suggestion_state(key, "active")
    return {"ok": True}


@app.post("/api/messages/{mid}/proposals/{idx}/dismiss")
def dismiss_proposal(mid: int, idx: int):
    _set_proposal(mid, idx, {"status": "dismissed"})
    return {"ok": True}


def _set_proposal(mid, idx, patch):
    msg = store.get_message(mid)
    if not msg or idx >= len(msg["payload"].get("proposals", [])):
        raise HTTPException(404, "Proposal not found")
    msg["payload"]["proposals"][idx].update(patch)
    store.update_payload(mid, msg["payload"])


class FeedbackIn(BaseModel):
    rating: int
    comment: str | None = None


@app.post("/api/messages/{mid}/feedback")
def feedback(mid: int, f: FeedbackIn):
    store.add_feedback(mid, f.rating, f.comment)
    msg = store.get_message(mid)
    if msg:
        msg["payload"]["feedback"] = f.rating
        store.update_payload(mid, msg["payload"])
    return {"ok": True}


# ---------------------------------------------------------------- dashboard
_dash_cache: dict = {}


def _manage_version():
    """Campaign management (status, decisions, budgets) also changes the dashboard; include it in the cache key."""
    with db.connect(m.DB) as c:
        return c.execute("SELECT (SELECT COUNT(*) || ':' || COALESCE(MAX(id), 0) FROM campaign_events) || '|' || "
                         "(SELECT COALESCE(MAX(updated_at), '') FROM campaign_budgets) || '|' || "
                         "(SELECT COALESCE(MAX(updated_at), '') FROM campaign_settings) || '|' || "
                         "(SELECT COUNT(*) || ':' || COALESCE(MAX(id), 0) FROM collections) || '|' || "
                         "(SELECT COALESCE(MAX(value), '') FROM app_settings)").fetchone()[0]


@app.get("/api/dashboard")
def dashboard(as_of: str = m.DEFAULT_AS_OF):
    """All dashboard sections in one payload. Cached per (as_of, data version, management version, thresholds),
    so it is recomputed automatically whenever any of them change."""
    key = (as_of[:10], store.data_version(), _manage_version(), json.dumps(A.thresholds(), sort_keys=True))
    if key not in _dash_cache:
        if len(_dash_cache) > 64:
            _dash_cache.clear()
        shared = _shared_get(("dash",) + key)  # task edits don't invalidate this part
        _dash_cache[key] = shared or json.loads(json.dumps(_clean(A.dashboard(as_of)), default=str))
        if not shared:
            _shared_put(("dash",) + key, _dash_cache[key])
    return {**_dash_cache[key], "data_version": key[1]}


_brief_cache: dict = {}


def _work_version():
    """Tasks and suggestion states change the brief (Do next, due tasks) without changing the data."""
    with db.connect(m.DB) as c:
        return c.execute("SELECT (SELECT COUNT(*) || ':' || COALESCE(MAX(task_id), 0) || ':' || COALESCE(MAX(updated_at), '') "
                         "FROM tasks) || '|' || (SELECT COUNT(*) || ':' || COALESCE(MAX(updated_at), '') FROM suggestion_state)").fetchone()[0]


@app.get("/api/home")
def home(as_of: str = m.DEFAULT_AS_OF, owner: str | None = None):
    """The master Dashboard in one call: the brief (status, Focus) + the analytics bundle (KPIs, deep-dive tabs).
    Both parts are cached until the data, campaign management, tasks or suggestion states change."""
    key = (as_of[:10], owner or "", store.data_version(), _manage_version(), _work_version())
    shared = _shared_get(("home",) + key)  # serverless: another instance may have computed it already
    if shared:
        return shared
    if key not in _brief_cache:
        if len(_brief_cache) > 128:
            _brief_cache.clear()
        _brief_cache[key] = _j(A.today(as_of, owner or None))
    out = {"brief": _brief_cache[key], "dash": dashboard(as_of), "data_version": key[2]}
    _shared_put(("home",) + key, out)
    return out


def _shared_key(parts):
    import hashlib
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()


def _shared_get(parts):
    """Postgres-backed result cache shared by all serverless instances (cold starts skip recomputation)."""
    if not db.IS_PG:
        return None
    try:
        with db.connect() as c:
            r = c.execute("SELECT value FROM result_cache WHERE key = ?", (_shared_key(parts),)).fetchone()
        return json.loads(r[0]) if r else None
    except Exception:
        return None


def _shared_put(parts, value):
    if not db.IS_PG:
        return
    try:
        with db.connect() as c:
            c.execute("INSERT INTO result_cache (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                      (_shared_key(parts), json.dumps(value, default=str)))
            c.execute("DELETE FROM result_cache WHERE created_at < ?", (_cache_cutoff(),))
    except Exception:
        pass


def _cache_cutoff():
    from datetime import datetime, timedelta
    return (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S")


@app.get("/api/campaigns/{cid}")
def campaign(cid: str, as_of: str = m.DEFAULT_AS_OF):
    d = A.campaign_detail(cid, as_of)
    if "error" in d:
        raise HTTPException(404, d["error"])
    return json.loads(json.dumps(_clean(d), default=str))


@app.get("/api/settings/thresholds")
def get_thresholds():
    return A.thresholds()


@app.put("/api/settings/thresholds")
def put_thresholds(t: dict):
    cur = A.thresholds()
    for k, v in t.items():  # shallow-merge known sections only
        if k in cur and isinstance(cur[k], dict) and isinstance(v, dict):
            cur[k].update(v)
        elif k in ("stall_days",):
            cur[k] = int(v)
    A.save_thresholds(cur)
    return cur


# ---------------------------------------------------------------- meta + data edits
@app.get("/api/meta")
def meta():
    ev = m._q("SELECT * FROM event").iloc[0].to_dict()
    owners = m.all_owners().owner_name.tolist()
    return {"data_version": store.data_version(), "as_of_min": ev["history_start"][:10],
            "as_of_max": ev["history_end"][:10], "default_as_of": m.DEFAULT_AS_OF, "event": ev,
            "owners": owners, "api_keys": len(api_keys()), "models": MODELS}


@app.get("/api/data/version")
def version():
    return {"data_version": store.data_version()}


class StageIn(BaseModel):
    opportunity_id: str
    stage: str
    effective_date: str
    proposed_value_inr: int | None = None
    confirmed_value_inr: int = 0


@app.get("/api/opportunities")
def opportunities():
    return m.pipeline()["opportunities"]


@app.post("/api/data/opportunity-stage")
def set_stage(s: StageIn):
    if s.stage not in m.STAGE_ORDER:
        raise HTTPException(400, f"stage must be one of {m.STAGE_ORDER}")
    with db.connect(m.DB) as c:
        last = c.execute("SELECT opportunity_name, brand_name, proposed_value_inr, owner_name, brand_id, owner_id "
                         "FROM opp_history WHERE opportunity_id=? ORDER BY effective_at DESC LIMIT 1",
                         (s.opportunity_id,)).fetchone()
        if not last:
            raise HTTPException(404, "Unknown opportunity")
        n = c.execute("SELECT COUNT(*) FROM opp_history").fetchone()[0]
        c.execute("INSERT INTO opp_history (opportunity_name, brand_name, stage, proposed_value_inr, confirmed_value_inr,"
                  " owner_name, effective_at, history_id, opportunity_id, brand_id, owner_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (last[0], last[1], s.stage, s.proposed_value_inr or last[2],
                   s.confirmed_value_inr if s.stage == "partner_confirmed" else 0, last[3],
                   f"{s.effective_date[:10]} 18:00:00", f"OHUI{n + 1:05d}", s.opportunity_id, last[4], last[5]))
    return {"ok": True, "data_version": store.data_version()}


@app.post("/api/data/reset")
def reset_data(full: bool = False):
    """full=False: restore source data (deal edits removed), keep campaign management. full=True: also clear
    campaign settings, app campaigns, decisions and budgets edits. Tasks and chats are always kept."""
    mg.reset(full)
    _dash_cache.clear()
    _brief_cache.clear()
    return {"ok": True, "full": full, "data_version": store.data_version()}


# ---------------------------------------------------------------- dataset upload
@app.get("/api/data/active")
def active_dataset():
    return _j(ds.active())


@app.post("/api/data/upload")
async def upload_dataset(file: UploadFile = File(...)):
    content = await file.read()
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(400, "The file is larger than 8 MB; upload the workbook or a zip of its CSVs.")
    return _j(ds.stage_upload(file.filename, content))


@app.post("/api/data/upload/{dataset_id}/apply")
def apply_dataset(dataset_id: int, keep_management: bool = True):
    r = ds.apply_upload(dataset_id, keep_management)
    _dash_cache.clear(); _brief_cache.clear()
    return _j(r)


@app.post("/api/data/restore-original")
def restore_original():
    r = ds.restore_original()
    _dash_cache.clear(); _brief_cache.clear()
    return _j(r)


# ---------------------------------------------------------------- campaign management
@app.get("/api/campaigns")
def campaigns(as_of: str = m.DEFAULT_AS_OF, owner: str | None = None):
    return _j(A.campaign_list(as_of, owner or None))


class CampaignIn(BaseModel):
    name: str
    channel: str
    owner_name: str
    planned_start_at: str
    planned_end_at: str
    effective_date: str
    objective: str = ""
    audience: str = ""
    budget_inr: int = 0
    budget_basis: str = ""
    goal_confirmed: int | None = None
    goal_qualified: int | None = None
    actor: str | None = None


@app.post("/api/campaigns")
def create_campaign(c: CampaignIn):
    return mg.create_campaign(**c.model_dump())


class CampaignPatch(BaseModel):
    effective_date: str
    actor: str | None = None
    rationale: str | None = None
    status: str | None = None
    owner_name: str | None = None
    planned_start_at: str | None = None
    planned_end_at: str | None = None
    goal_confirmed: int | None = None
    goal_qualified: int | None = None
    budget_inr: int | None = None
    budget_basis: str | None = None


@app.patch("/api/campaigns/{cid}")
def patch_campaign(cid: str, p: CampaignPatch):
    return mg.update_campaign(cid, **p.model_dump())


class DecisionIn(BaseModel):
    decision: str
    rationale: str
    effective_date: str
    actor: str | None = None
    new_budget: int | None = None
    review_task: bool = True


@app.post("/api/campaigns/{cid}/decisions")
def decide(cid: str, d: DecisionIn):
    return mg.record_decision(cid, **d.model_dump())


@app.get("/api/deals")
def deals(as_of: str = m.DEFAULT_AS_OF, owner: str | None = None, campaign: str | None = None, q: str | None = None):
    pipe = m.pipeline(as_of, stalled_days=A.thresholds()["stall_days"])["opportunities"]
    camps = dict(m._q("SELECT campaign_name, sponsor_campaign_id FROM campaigns_effective").values)
    tasks = [t for t in m.list_tasks()["tasks"] if t["status"] != "done"]
    cs = A.cash_summary(as_of)
    cash_by = {x["opportunity_id"]: {k: x[k] for k in ("state", "collected_inr", "po_date", "due_date", "overdue", "simulated")}
               for x in cs["deals"]} if cs["tracking"] else {x["opportunity_id"]: {"state": "untracked"} for x in cs["deals"]}
    out = []
    for o in pipe:
        if owner and o["owner"] != owner:
            continue
        cid = camps.get(o["originating_campaign"])
        if campaign and cid != campaign:
            continue
        if q and q.lower() not in (o["brand"] or "").lower():
            continue
        out.append({**o, "campaign_id": cid, "cash": cash_by.get(o["opportunity_id"]),
                    "open_tasks": sum(1 for t in tasks if o["opportunity_id"] in (t.get("entity_ids") or [])
                                      or o["opportunity_id"] in (t.get("linked_entity") or ""))})
    return _j({"as_of": as_of, "deals": out, "stages": m.STAGE_ORDER, "lost_reasons": mg.LOST_REASONS})


class DealIn(BaseModel):
    brand_id: str
    campaign_id: str
    proposed_value: int
    effective_date: str
    support_type: str = "cash"
    actor: str | None = None


@app.post("/api/deals")
def create_deal(d: DealIn):
    return mg.create_deal(d.brand_id, d.campaign_id, d.proposed_value, d.effective_date, d.support_type, actor=d.actor)


class MoveIn(BaseModel):
    stage: str
    effective_date: str
    confirmed_value: int | None = None
    reason: str | None = None
    actor: str | None = None


@app.post("/api/deals/{oid}/move")
def move_deal(oid: str, mv: MoveIn):
    return mg.move_deal(oid, mv.stage, mv.effective_date, mv.confirmed_value, mv.reason, mv.actor)


class DealPatch(BaseModel):
    effective_date: str
    proposed_value: int | None = None
    owner_name: str | None = None
    actor: str | None = None


@app.patch("/api/deals/{oid}")
def patch_deal(oid: str, p: DealPatch):
    return mg.update_deal(oid, p.effective_date, p.proposed_value, p.owner_name, p.actor)


@app.post("/api/deals/{oid}/undo")
def undo_deal(oid: str):
    return mg.undo_deal(oid)


@app.get("/api/deals/{oid}/timeline")
def deal_timeline(oid: str):
    return _j(mg.deal_timeline(oid))


class CollectionIn(BaseModel):
    status: str
    event_date: str
    amount_inr: int | None = None
    due_date: str | None = None
    note: str | None = None
    actor: str | None = None


@app.post("/api/deals/{oid}/collections")
def record_collection(oid: str, c: CollectionIn):
    return mg.record_collection(oid, c.status, c.event_date, c.amount_inr, c.due_date, c.note, c.actor)


@app.get("/api/cash")
def cash(as_of: str = m.DEFAULT_AS_OF):
    return _j(A.cash_summary(as_of))


@app.get("/api/data/demo-workspace")
def demo_status():
    return mg.demo_workspace_status()


@app.post("/api/data/demo-workspace")
def load_demo_workspace():
    r = mg.load_demo_workspace()
    _dash_cache.clear(); _brief_cache.clear()
    return r


@app.delete("/api/data/demo-workspace")
def remove_demo_workspace():
    r = mg.remove_demo_workspace()
    _dash_cache.clear(); _brief_cache.clear()
    return r


@app.post("/api/data/sample-collections")
def load_sample_collections():
    return mg.load_sample_collections()


@app.delete("/api/data/sample-collections")
def clear_sample_collections():
    return mg.clear_sample_collections()


@app.get("/api/brands")
def brands(q: str = ""):
    return m._q("SELECT brand_id, brand_name, industry, owner_name FROM brands WHERE brand_name LIKE ? ORDER BY brand_name LIMIT 20",
                (f"%{q}%",)).to_dict("records")


@app.get("/api/changes")
def changes(since: str | None = None, limit: int = 50):
    return mg.recent_changes(since, limit)


class ExecuteIn(BaseModel):
    as_of: str = m.DEFAULT_AS_OF
    actor: str | None = None
    overrides: dict | None = None


@app.post("/api/messages/{mid}/proposals/{idx}/execute")
def execute_proposal(mid: int, idx: int, body: ExecuteIn):
    """Run a chatbot-proposed campaign/deal change after the user confirmed it (nothing runs before this)."""
    msg = store.get_message(mid)
    props = (msg or {}).get("payload", {}).get("proposals", [])
    if idx >= len(props):
        raise HTTPException(404, "Proposal not found")
    p = {**props[idx], **(body.overrides or {})}
    date = p.get("effective_date") or body.as_of
    if p.get("type") == "deal_update":
        if p.get("collection_status"):
            res = mg.record_collection(p["opportunity_id"], p["collection_status"], date, p.get("amount_inr"),
                                       p.get("due_date"), p.get("rationale"), body.actor)
        elif p.get("stage"):
            res = mg.move_deal(p["opportunity_id"], p["stage"], date, p.get("confirmed_value"), p.get("reason"), body.actor)
        else:
            res = mg.update_deal(p["opportunity_id"], date, p.get("proposed_value"), p.get("owner_name"), body.actor)
    elif p.get("type") == "campaign_change":
        if p.get("decision"):
            res = mg.record_decision(p["campaign_id"], p["decision"], p.get("rationale") or "Agreed with the analyst",
                                     date, body.actor, new_budget=p.get("budget_inr"))
        else:
            fields = {k: p.get(k) for k in ("status", "owner_name", "planned_start_at", "planned_end_at", "goal_confirmed",
                                              "goal_qualified", "budget_inr") if p.get(k) not in (None, "")}
            res = mg.update_campaign(p["campaign_id"], date, body.actor, rationale=p.get("rationale"), **fields)
    else:
        raise HTTPException(400, "This proposal is a task; confirm it with POST /api/tasks.")
    _set_proposal(mid, idx, {"status": "confirmed", "result": res})
    return res


@app.on_event("startup")
def _prewarm():
    """Compute the default dashboard in the background so the first visitor doesn't wait for a cold cache.
    (Skipped on serverless, where background threads are frozen between requests.)"""
    import os
    if not os.getenv("VERCEL"):
        threading.Thread(target=lambda: home(m.DEFAULT_AS_OF, None), daemon=True).start()


# ---------------------------------------------------------------- frontend (production build)
DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
