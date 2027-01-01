# Alumnx assistant

A WhatsApp-style AI agent for Alumnx AI Labs. In one chat it:

- answers questions using only the Alumnx Knowledge Base, and says so when the answer is not there
- reads a resume (PDF or .docx) and recommends jobs from Alumnx Jobs, with the reason each job fits and its link
- remembers past chats, and tracks tokens and estimated cost for every step

The Alumnx team gets a dashboard with question types, feedback, sentiment, tokens and cost.

## How it works

User → Context (the most relevant parts of the Alumnx document, resume profile, past chats) → Agent (Gemini with two job tools) → Reply → Database → Dashboard

| File | What it does |
|---|---|
| `app/agent.py` | The agent: instructions, memory and tool calls |
| `app/knowledge.py` | Splits the Alumnx document, stores the parts and finds the relevant ones |
| `app/jobs.py` | Searches Alumnx Jobs through MCP, scores and ranks the results |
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

In another terminal, run `python -m scripts.index_kb` once, so the agent can search the Knowledge Base.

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
4. Put the same `DATABASE_URL` and `GEMINI_API_KEY` in your own `.env` and run `python -m scripts.index_kb` once. This stores the Knowledge Base in the vector database.
5. Deploy.

To load a newer Knowledge Base, run `python scripts/sync_kb.py`, then `python -m scripts.index_kb`, then deploy again. Only the changed parts are sent to Gemini.

## Why it is built this way

- **One agent.** The work is a chat plus a job search. More agents would add cost and more ways to fail.
- **Only the relevant parts are sent (RAG).** The document is split by its own headings, so a fee table or a week of the curriculum is never cut in half. Each part keeps its section name. For each question, the 8 parts closest in meaning go to Gemini instead of the whole document.
- **pgvector in Supabase, not a separate vector database.** Supabase is already the database, and there are only about 45 parts. Chroma would need its own server, because Vercel does not keep files between requests.
- **If the search fails, the whole document is sent.** That costs more for one question, but the user still gets an answer.
- **The resume is read on upload**, not by an agent decision, because an upload always needs reading.
- **Gemini compares skills, code checks and scores.** Gemini reads the main skills each job needs once, and the list is saved, so everyone is scored against the same list. It then says which of them the person has and must point to a skill in the resume as proof. Code drops any claim without real proof, then scores skills (50%), experience (30%) and role (20%), sorts the jobs and writes the reason. Links always come from the portal, never from the model.
- **Human feedback and AI sentiment are stored separately** and never added together.
- **Gemini 3.1 Flash-Lite for every step**, because it is the cheapest option and passed the 30 test questions.
- **Backup model.** If the main Gemini model is busy or over its limit, the next one answers (`GEMINI_BACKUPS`). Cost is recorded for the model that was really used.
- **Two keys.** The talent hunt key (`GEMINI_FDE_TALENT_HUNT_KEY`) goes through the organisers' server and is used first. If that server does not answer or the budget runs out, `GEMINI_API_KEY` takes over, so users still get a reply.
- **Job details come from two places.** The portal's search gives title, skills and experience; the job's public Alumnx page adds the description, so the ranking sees the real requirements.

Free Gemini keys have low limits per minute and per day, so use a key with credits for the deployed app.

## Safety

- Keys and the MCP link are read from environment variables only, and are never logged or sent to the browser.
- Only the two search tools can be called. `post_job` is blocked in code and tested.
- Emails and phone numbers are removed before resume text goes to Gemini. Names are not reliably removed from that text. Only a short profile is saved, not the file or its text, and users can delete it.
- Requests made with the talent hunt key are logged by the organisers, who say they can see them.
- The jobs portal receives that short profile, not the resume.
- Users can only open their own chats. The dashboard is limited to `ADMIN_EMAILS` and shows shortened email addresses.
- Costs are estimates from Google's paid prices, checked on 29 December 2026, including the 1 January 2027 change.
