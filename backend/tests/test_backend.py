"""Backend tests with a stand-in for TRiSM, so they run without network access or a real key.

Run from the backend folder:  python -m pytest -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from answers import check_reply  # noqa: E402
from app import Settings, create_app  # noqa: E402
from trism import TrismError, TrismReply, TrismTimeout  # noqa: E402
from users import hash_password  # noqa: E402

KEY = "cyb_TESTKEY_should_never_leave_the_server"
KPI = {"version": 1, "view": "kpi", "title": "Own-damage claims, Nov 2026 vs Oct 2026",
       "text": "We got 935 own-damage claims in November, 17.0% fewer than the 1,127 in October.",
       "standalone_question": "How many own-damage claims did we get last month, vs the month before?",
       "kpi": {"value": 935, "unit": "count", "label": "Nov 2026", "compare": {"label": "Oct 2026", "value": 1127}},
       "provenance": {"sql": ["SELECT ..."], "tables": ["claims"], "row_count": 2, "data_as_of": "2026-12-13"}}
TREND = {"version": 1, "view": "trend", "title": "Claims by month", "text": "Claims rose.",
         "chart": {"type": "line", "labels": ["2026-10", "2026-11"], "series": [{"name": "Claims", "data": [1127, 935]}],
                   "unit": "count"},
         "provenance": {"sql": ["SELECT ..."]}}


class FakeTrism:
    """Records calls and replies with whatever the test queues up."""

    def __init__(self):
        self.replies = []
        self.calls = []
        self.deleted = []
        self.next_id = 0

    def chat(self, message, conversation_id=None, end_user_id=None):
        self.calls.append({"message": message, "conversation_id": conversation_id, "end_user_id": end_user_id})
        reply = self.replies.pop(0) if self.replies else json.dumps(KPI)
        if isinstance(reply, Exception):
            raise reply
        if not conversation_id:
            self.next_id += 1
            conversation_id = f"conv-{self.next_id}"
        return TrismReply(conversation_id=conversation_id, content=reply)

    def delete_conversation(self, conversation_id):
        self.deleted.append(conversation_id)


@pytest.fixture
def env(tmp_path):
    users = tmp_path / "users.json"
    users.write_text(json.dumps({"khadejah": hash_password("correct-horse"), "other": hash_password("other-pass1")}))
    settings = Settings(trism_api_key=KEY, session_secret="s" * 40, users_file=users, data_dir=tmp_path / "data")
    fake = FakeTrism()
    return create_app(settings, trism=fake), fake


def signed_in(app, username="khadejah", password="correct-horse"):
    client = TestClient(app)
    assert client.post("/api/login", json={"username": username, "password": password}).status_code == 200
    return client


# ---------- sign-in ----------

def test_api_needs_sign_in(env):
    app, _ = env
    client = TestClient(app)
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/ask", json={"question": "hi"}).status_code == 401


def test_wrong_password_is_refused(env):
    app, _ = env
    assert TestClient(app).post("/api/login", json={"username": "khadejah", "password": "nope"}).status_code == 401


def test_sign_in_and_out(env):
    app, _ = env
    client = signed_in(app)
    assert client.get("/api/me").json() == {"user": "khadejah"}
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401


# ---------- asking ----------

def test_ask_returns_the_agents_answer(env):
    app, fake = env
    r = signed_in(app).post("/api/ask", json={"question": "How many own-damage claims last month?"}).json()
    assert r["answer"] == KPI and r["fallback"] is False and r["conversation_id"] == "conv-1"
    assert fake.calls[0]["end_user_id"] == "khadejah"


def test_follow_up_reuses_the_conversation(env):
    app, fake = env
    client = signed_in(app)
    first = client.post("/api/ask", json={"question": "Own-damage claims last month?"}).json()
    client.post("/api/ask", json={"question": "now only Riyadh", "conversation_id": first["conversation_id"]})
    assert fake.calls[1] == {"message": "now only Riyadh", "conversation_id": "conv-1", "end_user_id": "khadejah"}


def test_someone_elses_conversation_is_refused(env):
    app, _ = env
    assert signed_in(app).post("/api/ask", json={"question": "x", "conversation_id": "conv-99"}).status_code == 400


def test_new_conversation_deletes_it_in_trism(env):
    app, fake = env
    client = signed_in(app)
    cid = client.post("/api/ask", json={"question": "q"}).json()["conversation_id"]
    client.delete(f"/api/conversations/{cid}")
    assert fake.deleted == [cid]
    assert client.post("/api/ask", json={"question": "q2", "conversation_id": cid}).status_code == 400


def test_timeout_and_errors_come_back_as_messages(env):
    app, fake = env
    client = signed_in(app)
    fake.replies = [TrismTimeout("No answer from TRiSM within 45 seconds."), TrismError("TRiSM refused the cockpit's API key.")]
    r1 = client.post("/api/ask", json={"question": "q"})
    r2 = client.post("/api/ask", json={"question": "q"})
    assert r1.status_code == 504 and r1.json()["error"] == "timeout"
    assert r2.status_code == 502 and "refused" in r2.json()["detail"]


def test_refresh_uses_a_fresh_conversation_and_cleans_up(env):
    app, fake = env
    r = signed_in(app).post("/api/refresh", json={"question": KPI["standalone_question"]}).json()
    assert r["answer"] == KPI
    assert fake.calls[0]["conversation_id"] is None and fake.deleted == ["conv-1"]


def test_refresh_asks_for_the_same_view(env):
    app, fake = env
    signed_in(app).post("/api/refresh", json={"question": "Split of claims by customer type", "view": "share"})
    assert fake.calls[0]["message"].startswith("Split of claims by customer type")
    assert 'view "share"' in fake.calls[0]["message"]
    assert signed_in(app).post("/api/refresh", json={"question": "q", "view": "pie"}).status_code == 422


# ---------- acceptance criterion 6: a bad answer becomes plain text ----------

@pytest.mark.parametrize("content, problem", [
    ("Sorry, I could not do that.", "not JSON"),
    ('{"version": 1, "view": "kpi", "title": "t", "text": "only text, no kpi"}', "kpi missing"),
    ('{"version": 1, "view": "pie", "title": "t", "text": "x"}', "unknown view"),
    (json.dumps({**TREND, "chart": {**TREND["chart"], "series": [{"name": "Claims", "data": [1]}]}}), "length mismatch"),
    ('{"version": 1, "view": "kpi", "title": "t", "text": "x", "kpi": {"value": NaN, "unit": "count"}, "provenance": {"sql": []}}', "NaN"),
    ('{"version": 1, "view": "text", "title": "t", "text": "x", "html": "<script>alert(1)</script>"}', "extra field"),
    ("[1, 2, 3]", "not an object"),
    ("", "empty"),
])
def test_broken_answers_fall_back_to_text(env, content, problem):
    app, fake = env
    fake.replies = [content]
    r = signed_in(app).post("/api/ask", json={"question": "q"}).json()
    assert r["fallback"] is True, problem
    assert r["answer"]["view"] == "text" and r["answer"]["text"]
    assert set(r["answer"]) == {"version", "view", "title", "text"}


def test_json_in_a_code_fence_is_accepted():
    answer, problems = check_reply("```json\n" + json.dumps(TREND) + "\n```")
    assert answer == TREND and problems == []


# ---------- acceptance criterion 5: the key stays on the server ----------

def test_api_key_never_appears_in_any_response(env):
    app, fake = env
    client = TestClient(app)
    responses = [client.get("/"), client.get("/health"),
                 client.post("/api/login", json={"username": "khadejah", "password": "correct-horse"}),
                 client.get("/api/me"), client.post("/api/ask", json={"question": "q"}),
                 client.get("/api/draft"), client.get("/api/reports")]
    fake.replies = [TrismError("TRiSM refused the cockpit's API key.")]
    responses.append(client.post("/api/ask", json={"question": "q"}))
    for r in responses:
        assert KEY not in r.text
        assert KEY not in json.dumps(dict(r.headers))
    assert all(KEY not in c for c in client.cookies.values())


# ---------- acceptance criterion 7: pins and reports are saved on the server ----------

def card(i):
    return {"id": f"card-{i}", "question": f"question {i}", "answer": KPI, "pinned_at": "2026-12-17T09:00:00Z"}


def test_draft_survives_a_reload_in_order(env):
    app, _ = env
    client = signed_in(app)
    client.put("/api/draft", json={"cards": [card(2), card(1), card(3)]})
    again = signed_in(app)  # a new browser session, same user
    assert [c["id"] for c in again.get("/api/draft").json()["cards"]] == ["card-2", "card-1", "card-3"]


def test_reports_save_reopen_rename_reorder_delete(env):
    app, _ = env
    client = signed_in(app)
    rid = client.post("/api/reports", json={"name": "Weekly motor review", "cards": [card(1), card(2)]}).json()["id"]
    assert client.get("/api/reports").json()["reports"][0]["card_count"] == 2
    client.put(f"/api/reports/{rid}", json={"name": "Weekly review", "cards": [card(2), card(1)]})
    report = client.get(f"/api/reports/{rid}").json()
    assert report["name"] == "Weekly review" and [c["id"] for c in report["cards"]] == ["card-2", "card-1"]
    assert client.delete(f"/api/reports/{rid}").status_code == 200
    assert client.get(f"/api/reports/{rid}").status_code == 404


def test_users_cannot_see_each_others_reports(env):
    app, _ = env
    rid = signed_in(app).post("/api/reports", json={"name": "Mine", "cards": [card(1)]}).json()["id"]
    other = signed_in(app, "other", "other-pass1")
    assert other.get(f"/api/reports/{rid}").status_code == 404
    assert other.get("/api/reports").json()["reports"] == []
    assert other.delete(f"/api/reports/{rid}").status_code == 404
