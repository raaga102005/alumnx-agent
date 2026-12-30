from app import db, knowledge, llm
from tests import fakes


def test_answer_has_source_tokens_and_cost(chat):
    view = chat("What does it cost?").json()
    reply = view["messages"][-1]
    assert "20,060" in reply["text"] and "Source:" in reply["text"]
    assert reply["usage"]["input"] >= 1000 and reply["usage"]["output"] == 100
    assert reply["usage"]["cost"] > 0 and [s["stage"] for s in reply["usage"]["stages"]] == ["knowledge search", "answer"]


def test_knowledge_base_and_history_reach_gemini(chat, gemini):
    chat("What is the fee for the Accelerator with Placement Support?")
    chat("And the other one?")
    contents, config = gemini.requests[-1]
    assert "₹25,000" in config.system_instruction[1]  # found through the previous question
    assert len(config.system_instruction[1]) < len(knowledge.FULL_TEXT) / 2  # not the whole document
    assert [c.role for c in contents] == ["user", "model", "user"]


def test_chat_can_be_reopened_after_signing_in_again(user, chat, login):
    chat("What does it cost?")
    again = login()
    saved = again.get("/api/conversations").json()
    assert saved[0]["title"] == "What does it cost?"
    assert len(again.get(f"/api/conversations/{saved[0]['id']}").json()["messages"]) == 2


def test_long_chat_is_summarised_and_stays_short(user, chat, gemini, monkeypatch):
    monkeypatch.setattr(db, "messages_since", lambda *a: 0)  # no rate limit here
    for i in range(10):
        view = chat(f"question {i}").json()
        user.post(f"/api/messages/{view['reply_id']}/after")
    chat_row = db.rows(db.conversations.select())[0]
    assert "Python developer" in chat_row["summary"]
    chat("one more")
    contents, config = gemini.requests[-1]
    assert len(contents) <= 19 and contents[0].role == "user"
    assert "Python developer who asked" in config.system_instruction[1]


def test_gemini_failure_is_explained(chat, gemini):
    gemini.broken = True
    r = chat("hello")
    assert r.status_code == 502 and "try again" in r.json()["detail"]


def test_sending_too_fast_is_limited(chat):
    assert [chat("hi").status_code for _ in range(11)][-1] == 429


def test_keyword_search_shows_cards(chat, gemini):
    reply = chat("find AI Engineer jobs").json()["messages"][-1]
    assert [j["title"] for j in reply["jobs"]] == ["AI Engineer"]
    assert reply["jobs"][0]["link"] == "https://alumnx.com/jobs/2"
    assert len(reply["usage"]["stages"]) == 3
    assert fakes.portal_calls == [("keyword", "AI Engineer")]


def test_job_portal_failure_still_replies(chat, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "ALUMNX_MCP_URL", "")
    reply = chat("find jobs").json()["messages"][-1]
    assert reply["text"] == "Sorry, that did not work." and not reply["jobs"]


def test_backup_model_answers_when_main_is_busy(chat, gemini):
    gemini.broken = "gemini-3.1-flash-lite"
    assert "20,060" in chat("What does it cost?").json()["messages"][-1]["text"]
    assert {u["model"] for u in db.rows(db.usage.select())} == {"gemini-3.5-flash-lite", llm.EMBEDDING_MODEL}  # priced as the model used


def test_briefly_busy_models_are_tried_again(chat, gemini, monkeypatch):
    real, tries = gemini.generate_content, []

    def busy_once(model, contents, config):
        tries.append(model)
        gemini.broken = len(tries) <= 2  # every model is busy the first time
        return real(model=model, contents=contents, config=config)

    monkeypatch.setattr(gemini, "generate_content", busy_once)
    assert "20,060" in chat("What does it cost?").json()["messages"][-1]["text"]
    assert tries[2] == tries[0]


def test_whole_document_is_used_if_search_fails(chat, gemini):
    gemini.no_search = True
    assert chat("What does it cost?").status_code == 200
    assert knowledge.FULL_TEXT in gemini.requests[-1][1].system_instruction[1]


def test_source_line_is_short():
    from app.agent import _tidy_source
    assert _tidy_source("It is free.\nSource: [Programs > Mentorship]") == "It is free.\nSource: Mentorship"
    assert _tidy_source("Source: FDE Talent Hunt") == "Source: FDE Talent Hunt"
