import os
import tempfile

# Set before the app loads, so tests never touch real keys or data.
os.environ.update(DEV_LOGIN="1", SESSION_SECRET="test", ADMIN_EMAILS="admin@example.com", GEMINI_API_KEY="", GEMINI_FDE_TALENT_HUNT_KEY="",
                  ALUMNX_MCP_URL="", GEMINI_MODEL="gemini-3.1-flash-lite",
                  DATABASE_URL="sqlite:///" + tempfile.mkdtemp().replace("\\", "/") + "/test.db")
os.environ.pop("VERCEL", None)

import pytest
from fastapi.testclient import TestClient

from app import config, db, jobs, knowledge, llm
from app.main import app
from tests import fakes


@pytest.fixture
def gemini(monkeypatch):
    fake = fakes.FakeGemini()
    monkeypatch.setattr(llm, "client", lambda *_: fake)
    monkeypatch.setattr(config, "ALUMNX_MCP_URL", fakes.portal())
    monkeypatch.setattr(jobs, "add_details", lambda job: None)  # no web requests in tests
    llm._busy_until.clear()
    monkeypatch.setattr(llm, "RETRY_WAIT", 0)
    fakes.portal_calls.clear()
    return fake


@pytest.fixture
def login(gemini):
    db.meta.drop_all(db.engine)
    clients = []

    def make(email="asha@example.com"):
        c = TestClient(app)
        c.__enter__()
        clients.append(c)
        knowledge.index()
        assert c.post("/api/login", json={"email": email, "password": "secret1"}).status_code == 200
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)


@pytest.fixture
def user(login):
    return login()


@pytest.fixture
def chat(user):
    cid = user.post("/api/conversations").json()["id"]
    return lambda text: user.post(f"/api/conversations/{cid}/messages", json={"text": text})
