from datetime import date

from app import llm


def test_human_and_ai_feedback_stay_separate(user, chat, login):
    a = chat("What does it cost?").json()["reply_id"]
    b = chat("this is useless").json()["reply_id"]
    for mid in (a, b):
        assert user.post(f"/api/messages/{mid}/after").json()["ok"]
    user.post(f"/api/messages/{a}/feedback", json={"value": "neutral"})
    user.post(f"/api/messages/{a}/feedback", json={"value": "happy"})  # changed their mind
    admin = login("admin@example.com")
    s = admin.get("/api/admin/stats").json()
    assert s["feedback"]["human"] == {"happy": 1, "neutral": 0, "not_happy": 0}
    assert s["feedback"]["ai"] == {"happy": 0, "neutral": 1, "not_happy": 1}
    assert dict(s["categories"]) == {"Programs and fees": 1, "Other": 1}
    assert s["questions"] == 2 and s["tokens"]["input"] >= 4000
    assert {x["stage"] for x in s["stages"]} == {"knowledge search", "answer", "labelling"}
    assert s["chats"][0]["user"] == "as***@example.com" and s["chats"][0]["human"] == {"happy": 1}
    assert len(admin.get(f"/api/admin/conversations/{s['chats'][0]['id']}").json()["messages"]) == 4


def test_missed_labels_are_caught_up_once(chat, login):
    chat("What does it cost?")
    admin = login("admin@example.com")
    assert admin.post("/api/admin/label-missing").json()["labelled"] == 1
    assert admin.post("/api/admin/label-missing").json()["labelled"] == 0


def test_access_rules(user, chat, login):
    mid = chat("hi").json()["reply_id"]
    cid = user.get("/api/conversations").json()[0]["id"]
    assert user.get("/api/admin/stats").status_code == 403
    other = login("other@example.com")
    assert other.get(f"/api/conversations/{cid}").status_code == 404
    assert other.delete(f"/api/conversations/{cid}").status_code == 404
    assert other.post(f"/api/messages/{mid}/feedback", json={"value": "happy"}).status_code == 404
    other.cookies.set("session", "forged")
    other.post("/api/logout")
    other.cookies.clear()
    assert other.get("/api/me").status_code == 401 and other.get("/api/admin/stats").status_code == 401


def test_delete_chat_removes_everything(user, chat):
    from app import db
    mid = chat("hi").json()["reply_id"]
    user.post(f"/api/messages/{mid}/after")
    user.delete(f"/api/conversations/{user.get('/api/conversations').json()[0]['id']}")
    assert not any(db.rows(t.select()) for t in (db.conversations, db.messages, db.feedback, db.usage))


def test_cost_uses_the_price_of_the_day():
    before = llm.cost("gemini-3.8-flash", 1_000_000, 0, 1_000_000, date(2026, 12, 31))
    after = llm.cost("gemini-3.8-flash", 1_000_000, 0, 1_000_000, date(2027, 1, 1))
    assert (before, after) == (4.5, 9.0)
    assert llm.cost("gemini-3.8-flash", 1_000_000, 1_000_000, 0, date(2027, 1, 1)) == 0.15
