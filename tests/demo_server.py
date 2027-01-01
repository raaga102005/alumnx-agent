"""Runs the app with stand-in services and made-up data, to look at the pages without any keys.
Run: python -m tests.demo_server   then open http://localhost:8123 and sign in as admin@example.com with any password."""
from tests import conftest, fakes  # conftest sets safe test settings first

import uvicorn

from app import config, db, jobs, knowledge, llm

fake = fakes.FakeGemini()
llm.client = lambda *_: fake
jobs.add_details = lambda job: None
config.ALUMNX_MCP_URL = fakes.portal()
db.setup()
knowledge.index()
uvicorn.run(conftest.app, host="127.0.0.1", port=8123, log_level="warning")
