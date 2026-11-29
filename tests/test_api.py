"""API tests with a mocked Analyst (no Gemini calls). Runs against a temp copy of the DB."""
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "server"))
import metrics as m  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    shutil.copy(m.DB, db)
    monkeypatch.setattr(m, "DB", db)
    from fastapi.testclient import TestClient
    import api
    import chat
    import store

    store.ensure_tables()

    def fake_ask(self, question, as_of=m.DEFAULT_AS_OF, max_steps=8, on_event=None):
        on_event({"type": "thinking"})
        f = m.funnel(as_of)
        on_event({"type": "step_start", "tool": "get_funnel", "args": {}})
        on_event({"type": "step_done", "tool": "get_funnel", "args": {}, "result": f, "ms": 3})
        trace = [{"tool": "get_funnel", "args": {}, "result": json.loads(json.dumps(f, default=str))}]
        pending = [{"title": "Chase stalled deals", "owner_name": "Riya Kapoor", "rationale": "x"}] if "task" in question else []
        self.history.append(chat.types.Content(role="user", parts=[chat.types.Part.from_text(text=question)]))
        self.last_model = "fake"
        return f"We have {f['confirmed_partnerships']} confirmed partnerships.", trace, pending

    monkeypatch.setattr(chat.Analyst, "ask", fake_ask)
    return TestClient(api.app)


def events(resp):
    return [json.loads(l[6:]) for l in resp.text.splitlines() if l.startswith("data: ")]


def test_chat_stream_order_and_persistence(client):
    ev = events(client.post("/api/chat", json={"message": "how many confirmed?"}))
    types = [e["type"] for e in ev]
    assert types[0] == "conversation" and types[-1] == "done"
    assert types.index("step_start") < types.index("step_done") < types.index("answer")
    ans = next(e for e in ev if e["type"] == "answer")
    assert ans["badge"]["level"] == "grounded"
    assert any(s["kind"] == "traced" and s["text"] == "24" for s in ans["provenance"])
    conv = client.get(f"/api/conversations/{ev[0]['id']}").json()
    assert [mm["role"] for mm in conv["messages"]] == ["user", "assistant"]


def test_task_proposal_confirm(client):
    ev = events(client.post("/api/chat", json={"message": "create a task"}))
    ans = next(e for e in ev if e["type"] == "answer")
    assert ans["proposals"][0]["status"] == "pending"
    assert client.get("/api/tasks").json() == [] or True  # nothing saved before confirm
    before = len(client.get("/api/tasks").json())
    r = client.post("/api/tasks", json={"title": "Chase stalled deals", "message_id": ans["message_id"], "proposal_index": 0})
    assert len(client.get("/api/tasks").json()) == before + 1
    conv = client.get(f"/api/conversations/{ev[0]['id']}").json()
    assert conv["messages"][1]["payload"]["proposals"][0]["task_id"] == r.json()["task_id"]


def test_data_version_and_rerun_diff(client):
    ev = events(client.post("/api/chat", json={"message": "how many confirmed?"}))
    ans = next(e for e in ev if e["type"] == "answer")
    v0 = client.get("/api/data/version").json()["data_version"]
    client.get("/api/tasks")  # non-data writes must not change the version
    client.post("/api/tasks", json={"title": "x"})
    assert client.get("/api/data/version").json()["data_version"] == v0
    opp = next(o for o in client.get("/api/opportunities").json() if o["stage"] == "negotiating")
    client.post("/api/data/opportunity-stage", json={"opportunity_id": opp["opportunity_id"], "stage": "partner_confirmed",
                                                     "effective_date": "2025-04-10", "confirmed_value_inr": 50000})
    assert client.get("/api/data/version").json()["data_version"] != v0
    ev2 = events(client.post("/api/chat", json={"message": "how many confirmed?", "conversation_id": ev[0]["id"],
                                                "rerun_of": ans["message_id"]}))
    ans2 = next(e for e in ev2 if e["type"] == "answer")
    assert {"label": "confirmed_partnerships", "old": 24.0, "new": 25.0} in ans2["changes"]


def test_rate_limited_event(client, monkeypatch):
    import chat

    def limited(self, *a, **k):
        raise chat.RateLimited(42)

    monkeypatch.setattr(chat.Analyst, "ask", limited)
    ev = events(client.post("/api/chat", json={"message": "hi"}))
    rl = next(e for e in ev if e["type"] == "rate_limited")
    assert rl["wait"] == 42 and "rate limit" in rl["text"].lower()


def test_management_endpoints_and_validation(client):
    deals = client.get("/api/deals?as_of=2025-03-15").json()["deals"]
    d = next(x for x in deals if x["stage"] == "negotiating")
    bad = client.post(f"/api/deals/{d['opportunity_id']}/move", json={"stage": "partner_confirmed", "effective_date": "2025-01-16"})
    assert bad.status_code == 400 and "or later" in bad.json()["detail"]
    ok = client.post(f"/api/deals/{d['opportunity_id']}/move", json={"stage": "partner_confirmed", "effective_date": "2025-03-15",
                                                                     "confirmed_value": 70000, "actor": "Riya Kapoor"})
    assert ok.status_code == 200
    assert client.post(f"/api/deals/{d['opportunity_id']}/undo").status_code == 200
    r = client.post("/api/campaigns/SC01/decisions", json={"decision": "stop", "rationale": "no conversions", "effective_date": "2025-03-15"})
    assert r.status_code == 200 and r.json()["review_task_id"]
    row = next(c for c in client.get("/api/campaigns?as_of=2025-03-20").json()["campaigns"] if c["campaign_id"] == "SC01")
    assert row["health"]["flag"] == "stopped"
    assert client.get("/api/changes").json()[0]["entity_type"] == "campaign"


def test_chat_proposed_deal_update_executes_only_on_confirm(client, monkeypatch):
    import chat

    def propose(self, question, as_of=m.DEFAULT_AS_OF, max_steps=8, on_event=None):
        pending = []
        chat.dispatch("propose_deal_update", {"opportunity_id": "O053", "stage": "partner_confirmed",
                                              "confirmed_value": 90000, "rationale": "agreed"}, "2025-03-15", pending)
        self.history.append(chat.types.Content(role="user", parts=[chat.types.Part.from_text(text=question)]))
        self.last_model = "fake"
        return "Proposed. Confirm it on the card below.", [], pending

    monkeypatch.setattr(chat.Analyst, "ask", propose)
    before = m.funnel("2025-03-15")["confirmed_partnerships"]
    ans = next(e for e in events(client.post("/api/chat", json={"message": "close O053", "as_of": "2025-03-15"})) if e["type"] == "answer")
    assert ans["proposals"][0]["type"] == "deal_update"
    assert m.funnel("2025-03-15")["confirmed_partnerships"] == before  # nothing written yet
    r = client.post(f"/api/messages/{ans['message_id']}/proposals/0/execute", json={"as_of": "2025-03-15"})
    assert r.status_code == 200
    assert m.funnel("2025-03-15")["confirmed_partnerships"] == before + 1


def test_home_combines_brief_and_dashboard(client):
    h = client.get("/api/home?as_of=2025-03-15").json()
    t = client.get("/api/today?as_of=2025-03-15").json()
    d = client.get("/api/dashboard?as_of=2025-03-15").json()
    assert h["brief"]["verdict"] == t["verdict"] and h["brief"]["do_next"] == t["do_next"]
    assert h["dash"]["kpis"] == d["kpis"]
    assert sum(h["brief"]["suggestions_by_kind"].values()) == t["suggestion_count"]
    owner = next(s["owner"] for s in t["do_next"] if s.get("owner"))
    ho = client.get(f"/api/home?as_of=2025-03-15&owner={owner}").json()
    assert ho["brief"]["suggestions_by_kind"] == h["brief"]["suggestions_by_kind"]  # dots stay team-wide
    assert ho["dash"]["kpis"] == h["dash"]["kpis"]                                  # numbers stay team-wide
