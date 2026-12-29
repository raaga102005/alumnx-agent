"""The web server: pages, sign-in, chat, resume upload, feedback and dashboard."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import agent, analysis, auth, db, jobs, resume

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(_):
    db.setup()
    yield


app = FastAPI(title="Alumnx assistant", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def chat_page():
    return FileResponse(STATIC / "index.html")


@app.get("/dashboard")
def dashboard_page():
    return FileResponse(STATIC / "dashboard.html")


class Login(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=320)
    password: str = Field(min_length=6, max_length=200)


class Question(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class Feedback(BaseModel):
    value: Literal["happy", "neutral", "not_happy"]


@app.post("/api/login")
def login(body: Login, response: Response):
    auth.set_cookie(response, auth.login(body.email.lower(), body.password))
    return {"ok": True}


@app.post("/api/signup")
def signup(body: Login, response: Response):
    user = auth.signup(body.email.lower(), body.password)
    if not user:
        return {"ok": False, "message": "Check your email to confirm your account, then sign in."}
    auth.set_cookie(response, user)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(auth.current_user)):
    profile = db.get_profile(user["id"])
    return {"email": user["email"], "admin": user["admin"], "resume": profile and profile["headline"]}


@app.delete("/api/resume")
def delete_resume(user=Depends(auth.current_user)):
    db.delete_profile(user["id"])
    return {"ok": True}


def own_conversation(cid: str, user=Depends(auth.current_user)):
    conversation = db.get_conversation(cid, user["id"])
    if not conversation:
        raise HTTPException(404, "Chat not found.")
    return conversation


def check_limits(user):
    if db.messages_since(user["id"], 60) >= 10 or db.messages_since(user["id"], 86400) >= 200:
        raise HTTPException(429, "You are sending messages very quickly. Please wait a minute and try again.")


def chat_view(cid):
    """Messages with their feedback and token use, plus the chat's totals."""
    calls, given = db.conversation_usage(cid), db.conversation_feedback(cid)
    out = []
    for m in db.get_messages(cid):
        mine = [u for u in calls if u["message_id"] == m["id"]]
        out.append({"id": m["id"], "role": m["role"], "text": m["text"], "jobs": m["jobs"], "category": m["category"],
                    "created_at": m["created_at"].replace(tzinfo=m["created_at"].tzinfo or db.timezone.utc),
                    "feedback": {f["source"]: f["value"] for f in given if f["message_id"] == m["id"]},
                    "usage": {**db.totals(mine), "stages": [{"stage": u["stage"], "input": u["input_tokens"],
                              "output": u["output_tokens"], "cost": u["cost_usd"]} for u in mine]}})
    return {"messages": out, "usage": db.totals(calls)}


@app.get("/api/conversations")
def conversations(user=Depends(auth.current_user)):
    return db.list_conversations(user["id"])


@app.post("/api/conversations")
def new_conversation(user=Depends(auth.current_user)):
    return {"id": db.create_conversation(user, "New chat")}


@app.get("/api/conversations/{cid}")
def open_conversation(conversation=Depends(own_conversation)):
    return {"title": conversation["title"], **chat_view(conversation["id"])}


@app.delete("/api/conversations/{cid}")
def delete_conversation(conversation=Depends(own_conversation)):
    db.delete_conversation(conversation["id"])
    return {"ok": True}


def finish(conversation, title, text, found, calls):
    mid = db.add_message(conversation["id"], "assistant", text, found or None)
    db.save_usage(conversation["id"], mid, calls)
    if conversation["title"] == "New chat":
        db.rename_conversation(conversation["id"], title)
    return {"reply_id": mid, **chat_view(conversation["id"])}


@app.post("/api/conversations/{cid}/messages")
def ask(body: Question, conversation=Depends(own_conversation), user=Depends(auth.current_user)):
    check_limits(user)
    cid, calls = conversation["id"], []
    db.add_message(cid, "user", body.text.strip())
    try:
        text, found = agent.reply(conversation, db.get_messages(cid), db.get_profile(user["id"]), calls)
    except Exception as e:
        log.error("Reply failed: %s: %s", type(e).__name__, e)
        db.save_usage(cid, None, calls)  # tokens already spent still count
        raise HTTPException(502, "I could not reach the AI service. Please try again in a moment.")
    return finish(conversation, body.text.strip()[:60], text, found, calls)


@app.post("/api/conversations/{cid}/resume")
def upload_resume(file: UploadFile, conversation=Depends(own_conversation), user=Depends(auth.current_user)):
    check_limits(user)
    cid, calls = conversation["id"], []
    try:
        content = resume.read_text(file.filename or "", file.file.read(resume.MAX_BYTES + 1))
    except resume.ResumeError as e:
        raise HTTPException(400, str(e))
    db.add_message(cid, "user", "Resume uploaded")  # not the file name, which often contains a person's name
    try:
        profile = resume.make_profile(content, calls)
        db.save_profile(user["id"], profile)
    except resume.ResumeError as e:
        return finish(conversation, "Resume", str(e), [], calls)
    except Exception as e:
        log.error("Resume reading failed: %s: %s", type(e).__name__, e)
        db.save_usage(cid, None, calls)
        raise HTTPException(502, "I could not read your resume just now. Please try again in a moment.")
    text = f"I read your resume: {profile['headline']}.\nMain skills: {', '.join(profile['skills'][:8])}.\n\n"
    found = []
    try:
        found = [jobs.card(j) for j in jobs.by_resume(profile, calls)]
        if not found:
            text += "I found no matching jobs on Alumnx Jobs right now. You can ask me to search for a specific role."
        elif found[0]["score"] == "":
            text += "These jobs match your resume on Alumnx Jobs. I could not score them just now."
        elif found[0]["score"] < jobs.GOOD_FIT:
            text += "Nothing on Alumnx Jobs is a strong match right now. These are the closest."
        else:
            text += f"Here are the {len(found)} best matches on Alumnx Jobs." if len(found) > 1 else "Here is the best match on Alumnx Jobs."
    except Exception as e:
        log.error("Job matching failed: %s: %s", type(e).__name__, e)
        text += "I could not search Alumnx Jobs just now. Ask me to find jobs again in a moment, or see alumnx.com/jobs."
    return finish(conversation, "Resume and job matches", text, found, calls)


@app.post("/api/messages/{mid}/feedback")
def give_feedback(mid: int, body: Feedback, user=Depends(auth.current_user)):
    if not db.get_owned_message(mid, user["id"]):
        raise HTTPException(404, "Message not found.")
    db.save_feedback(mid, "human", body.value)
    return {"ok": True}


@app.post("/api/messages/{mid}/after")
def after_reply(mid: int, user=Depends(auth.current_user)):
    """Called by the chat page once a reply is on screen, so the user never waits for this work."""
    message = db.get_owned_message(mid, user["id"])
    if not message:
        raise HTTPException(404, "Message not found.")
    if message["category"]:
        return {"ok": True}
    calls, cid = [], message["conversation_id"]
    try:
        analysis.label(message, calls)
        agent.summarise_if_long(db.get_conversation(cid, user["id"]), calls)
    except Exception as e:
        log.error("After-reply work failed: %s: %s", type(e).__name__, e)
    db.save_usage(cid, mid, calls)
    return {"ok": True, **chat_view(cid)}


@app.get("/api/admin/stats", dependencies=[Depends(auth.admin_user)])
def admin_stats():
    return analysis.stats()


@app.post("/api/admin/label-missing", dependencies=[Depends(auth.admin_user)])
def label_missing():
    """Labels replies whose user closed the page too early. A few at a time."""
    done = 0
    for message in db.unlabelled(5):
        calls = []
        try:
            analysis.label(message, calls)
            done += 1
        except Exception as e:
            log.error("Labelling failed: %s: %s", type(e).__name__, e)
            break
        finally:
            db.save_usage(message["conversation_id"], message["id"], calls)
    return {"labelled": done}


@app.get("/api/admin/conversations/{cid}", dependencies=[Depends(auth.admin_user)])
def admin_conversation(cid: str):
    found = db.row(select(db.conversations).where(db.conversations.c.id == cid))
    if not found:
        raise HTTPException(404, "Chat not found.")
    return {"title": found["title"], "user": analysis.mask(found["user_email"]), **chat_view(cid)}
