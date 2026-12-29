# Alumnx assistant

A WhatsApp-style AI agent for Alumnx AI Labs. In one chat it:

- answers questions using only the Alumnx Knowledge Base, and says so when the answer is not there
- reads a resume (PDF or .docx) and recommends jobs from Alumnx Jobs, with the reason each job fits and its link
- remembers past chats, and tracks tokens and estimated cost for every step

The Alumnx team gets a dashboard with question types, feedback, sentiment, tokens and cost.

## How it works

User → Context (Alumnx document, resume profile, past chats) → Agent (Gemini with two job tools) → Reply → Database → Dashboard

| File | What it does |
|---|---|
| `app/agent.py` | The agent: instructions, memory and tool calls |
| `app/jobs.py` | Searches Alumnx Jobs through MCP and ranks the results |
| `app/resume.py` | Reads a resume into a short profile |
| `app/analysis.py` | Question type, AI sentiment and dashboard numbers |
| `app/llm.py` | The only file that calls Gemini, so every token is counted |
| `app/db.py`, `app/auth.py`, `app/main.py` | Database, sign-in and web server |
| `app/static/` | Chat page and dashboard |

## Run it on your computer

Needs Python 3.13. On Windows, keep the project in a short path such as `C:\alumnx-agent`, because long paths break some packages.

```
python -m venv .venv
.venv\Scripts\activate          (Mac or Linux: source .venv/bin/activate)
pip install -r requirements-dev.txt
copy .env.example .env          (Mac or Linux: cp .env.example .env)
```

In `.env`, fill in `GEMINI_API_KEY` and `ALUMNX_MCP_URL`, set `DEV_LOGIN=1`, and put your email in `ADMIN_EMAILS`. Then:

```
uvicorn app.main:app --reload
```

Open http://localhost:8000. With `DEV_LOGIN=1` any password works and data is kept in `local.db`.

To look around without any keys, run `python -m tests.demo_server` (made-up answers and jobs).

## Test it

```
pytest                  # no keys needed
python -m evals.run     # 30 questions with known answers, uses your Gemini key
```

## Deploy it (Supabase and Vercel)

1. Create a Supabase project. The app creates its own tables the first time it starts.
2. In Supabase, open Authentication and create two users: a test login for reviewers and one for the dashboard.
3. Import this repository in Vercel and add every setting from `.env.example` except `DEV_LOGIN`. Use the "Transaction pooler" connection string for `DATABASE_URL`.
4. Deploy.

To load a newer Knowledge Base, run `python scripts/sync_kb.py`, then deploy again.

## Why it is built this way

- **One agent.** The work is a chat plus a job search. More agents would add cost and more ways to fail.
- **No RAG yet.** The Knowledge Base is about 4,700 words, so Gemini gets all of it and no search step can miss an answer. It is sent as an unchanging first part, which Gemini can reuse from its cache at a lower price. If the document grows a lot, RAG would replace that part.
- **The resume is read on upload**, not by an agent decision, because an upload always needs reading.
- **Gemini scores jobs, code sorts them.** Each job gets 0 to 100 for skills (50%), experience (30%) and role (20%). Gemini knows that JS and JavaScript are the same; code keeps the order predictable. Links always come from the portal, never from the model.
- **Human feedback and AI sentiment are stored separately** and never added together.

- **Backup models.** If the main Gemini model is busy or over its limit, the next one answers (`GEMINI_BACKUPS`). Cost is recorded for the model that was really used.
- **Job details come from two places.** The portal's search gives title, skills and experience; the job's public Alumnx page adds the description, so the ranking sees the real requirements.

A free Gemini key allowed only 20 requests a day on Gemini 3.8 Flash when tested, so use a key with credits for the deployed app.

## Safety

- Keys and the MCP link are read from environment variables only, and are never logged or sent to the browser.
- Only the two search tools can be called. `post_job` is blocked in code and tested.
- Emails and phone numbers are removed before resume text goes to Gemini. Names are not reliably removed from that text. Only a short profile is saved, not the file or its text, and users can delete it.
- The jobs portal receives that short profile, not the resume.
- Users can only open their own chats. The dashboard is limited to `ADMIN_EMAILS` and shows shortened email addresses.
- Costs are estimates from Google's paid prices, checked on 29 December 2026, including the 1 January 2027 change.
