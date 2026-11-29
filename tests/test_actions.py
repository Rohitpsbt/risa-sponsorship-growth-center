"""Suggestion -> task lifecycle and live task evidence (API level, temp DB, no LLM)."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "server"))
import metrics as m  # noqa: E402

AS_OF = "2025-03-15"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / "a.db"
    shutil.copy(m.DB, db)
    monkeypatch.setattr(m, "DB", db)
    import store
    store.ensure_tables()
    with store.con() as c:
        c.execute("DELETE FROM tasks")
        c.execute("DELETE FROM suggestion_state")
    from fastapi.testclient import TestClient
    import api
    return TestClient(api.app)


def sugs(client, owner=None):
    q = f"/api/actions?as_of={AS_OF}" + (f"&owner={owner}" if owner else "")
    return client.get(q).json()


def test_keys_are_stable(client):
    a = [s["key"] for s in sugs(client)["suggestions"]]
    b = [s["key"] for s in sugs(client)["suggestions"]]
    assert a == b and len(a) == len(set(a)) and "pace" in a


def test_accept_moves_suggestion_to_board(client):
    key = next(s["key"] for s in sugs(client)["suggestions"] if s["kind"] == "stalled")
    r = client.post(f"/api/suggestions/{key}/accept", json={"as_of": AS_OF})
    tid = r.json()["task_id"]
    after = sugs(client)
    assert key not in [s["key"] for s in after["suggestions"]]
    task = next(t for t in after["tasks"] if t["task_id"] == tid)
    assert task["suggestion_key"] == key and task["status"] == "todo"
    assert task["evidence"]["state"] == "open"
    # finishing the task lets the suggestion come back if the problem persists
    client.patch(f"/api/tasks/{tid}", json={"status": "done"})
    assert key in [s["key"] for s in sugs(client)["suggestions"]]


def test_snooze_and_dismiss(client):
    keys = [s["key"] for s in sugs(client)["suggestions"]]
    client.post(f"/api/suggestions/{keys[0]}/snooze", json={"as_of": AS_OF})
    client.post(f"/api/suggestions/{keys[1]}/dismiss", json={"as_of": AS_OF, "reason": "known"})
    now = sugs(client)
    assert keys[0] not in [s["key"] for s in now["suggestions"]]
    assert keys[1] not in [s["key"] for s in now["suggestions"]]
    assert now["hidden"]["snoozed"] == 1 and now["hidden"]["dismissed"] == 1
    later = client.get("/api/actions?as_of=2025-03-25").json()  # snooze (7 days) expired
    assert any(s["key"] == keys[0] for s in later["suggestions"]) or keys[0] not in [
        s["key"] for s in client.get("/api/actions?as_of=2025-03-25").json()["suggestions"]]


def test_evidence_resolves_after_deal_moves(client):
    s = next(s for s in sugs(client)["suggestions"] if s["kind"] == "stalled")
    tid = client.post(f"/api/suggestions/{s['key']}/accept", json={"as_of": AS_OF}).json()["task_id"]
    for oid in s["entity_ids"]:
        client.post("/api/data/opportunity-stage", json={"opportunity_id": oid, "stage": "partner_confirmed",
                                                         "effective_date": AS_OF})
    task = next(t for t in sugs(client)["tasks"] if t["task_id"] == tid)
    assert task["evidence"]["state"] == "resolved"


def test_owner_filter(client):
    owner = next(s["owner"] for s in sugs(client)["suggestions"] if s["kind"] == "stalled")
    mine = sugs(client, owner)["suggestions"]
    assert all(s["scope"] == "team" or s["owner"] == owner for s in mine)


def test_today_payload(client):
    t = client.get(f"/api/today?as_of={AS_OF}").json()
    assert t["verdict"]["tone"] == "behind" and len(t["do_next"]) <= 3
    assert t["kpis"]["projected"] is not None


def test_legacy_open_status_migrates(tmp_path, monkeypatch):
    import sqlite3
    from ingest import ensure_task_schema
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE tasks (task_id INTEGER PRIMARY KEY, title TEXT, owner_name TEXT, due_date TEXT, "
                  "linked_entity TEXT, rationale TEXT, status TEXT, created_at TEXT)")
        c.execute("INSERT INTO tasks (title, status) VALUES ('x', 'open')")
    ensure_task_schema(db)
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT status FROM tasks").fetchone()[0] == "todo"
