"""Database tables and queries. Supabase Postgres when deployed, a local SQLite file on your computer."""
import json
import math
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import (JSON, Column, DateTime, Float, ForeignKey, Integer, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine, func, select, text)
from sqlalchemy.pool import NullPool
from sqlalchemy.types import UserDefinedType

from . import config

meta = MetaData()


def now():
    return datetime.now(timezone.utc)


conversations = Table(
    "conversations", meta,
    Column("id", String(36), primary_key=True),
    Column("user_id", String(64), index=True, nullable=False),
    Column("user_email", String(320), nullable=False),
    Column("title", String(80), nullable=False),
    Column("summary", Text, nullable=False, default=""),
    Column("summary_upto", Integer, nullable=False, default=0),  # last message id covered by the summary
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=now),
)
messages = Table(
    "messages", meta,
    Column("id", Integer, primary_key=True),
    Column("conversation_id", ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False),
    Column("role", String(10), nullable=False),  # user or assistant
    Column("text", Text, nullable=False),
    Column("jobs", JSON),
    Column("category", String(40)),  # question type, set by the AI after the reply
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
)
profiles = Table(
    "profiles", meta,
    Column("user_id", String(64), primary_key=True),
    Column("data", JSON, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=now),
)
feedback = Table(
    "feedback", meta,
    Column("id", Integer, primary_key=True),
    Column("message_id", ForeignKey("messages.id", ondelete="CASCADE"), nullable=False),
    Column("source", String(10), nullable=False),  # human or ai, never mixed
    Column("value", String(10), nullable=False),  # happy, neutral or not_happy
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
    UniqueConstraint("message_id", "source"),
)
usage = Table(
    "usage", meta,
    Column("id", Integer, primary_key=True),
    Column("conversation_id", ForeignKey("conversations.id", ondelete="CASCADE"), index=True, nullable=False),
    Column("message_id", Integer, index=True),  # the reply this call was made for
    Column("stage", String(30), nullable=False),
    Column("model", String(60), nullable=False),
    Column("input_tokens", Integer, nullable=False),
    Column("cached_tokens", Integer, nullable=False),
    Column("output_tokens", Integer, nullable=False),
    Column("cost_usd", Float, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=now),
)


class Vector(UserDefinedType):
    """A pgvector column. SQLite keeps the same text, "[0.1,0.2]", and compares it in Python."""
    cache_ok = True

    def get_col_spec(self, **_):
        return "VECTOR(768)"


kb_parts = Table(
    "kb_parts", meta,
    Column("hash", String(64), primary_key=True),  # of the text, so unchanged parts are not embedded again
    Column("text", Text, nullable=False),
    Column("embedding", Vector, nullable=False),
)


job_needs = Table(
    "job_needs", meta,
    Column("hash", String(64), primary_key=True),  # of the job's text, so a changed job is read again
    Column("skills", JSON, nullable=False),
)


def _engine():
    url = config.DATABASE_URL
    if url.startswith("sqlite"):
        return create_engine(url)
    url = url.replace("postgres://", "postgresql://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    # Supabase's transaction pooler does the pooling and does not support prepared statements.
    return create_engine(url, poolclass=NullPool, connect_args={"prepare_threshold": None})


engine = _engine()


def setup():
    if engine.dialect.name == "postgresql":
        with engine.begin() as c:
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions"))
    meta.create_all(engine)
    if engine.dialect.name == "postgresql":
        # Supabase exposes public tables over its web API. This blocks that route; only our server gets in.
        with engine.begin() as c:
            for t in meta.tables:
                c.execute(text(f'ALTER TABLE "{t}" ENABLE ROW LEVEL SECURITY'))


def rows(query):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(query).mappings()]


def row(query):
    found = rows(query)
    return found[0] if found else None


def kb_hashes():
    return {r["hash"] for r in rows(select(kb_parts.c.hash))}


def save_kb(current, new):
    """Adds the new parts and removes the ones no longer in the document."""
    with engine.begin() as c:
        c.execute(kb_parts.delete().where(kb_parts.c.hash.not_in(current)))
        for part in new:
            c.execute(text("INSERT INTO kb_parts (hash, text, embedding) VALUES (:hash, :text, CAST(:embedding AS vector))"
                           if engine.dialect.name == "postgresql" else
                           "INSERT INTO kb_parts (hash, text, embedding) VALUES (:hash, :text, :embedding)"),
                      {**part, "embedding": json.dumps(part["embedding"])})


def nearest_kb(vector, limit):
    """The parts closest in meaning, by cosine similarity."""
    if engine.dialect.name == "postgresql":
        q = text("SELECT text FROM kb_parts ORDER BY embedding <=> CAST(:v AS vector) LIMIT :n")
        return [r["text"] for r in rows(q.bindparams(v=json.dumps(vector), n=limit))]

    def cosine(a, b):
        return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b) or 1)
    found = rows(text("SELECT text, embedding FROM kb_parts"))
    return [r["text"] for r in sorted(found, key=lambda r: -cosine(json.loads(r["embedding"]), vector))[:limit]]


def get_job_needs(hashes):
    return {r["hash"]: r["skills"] for r in rows(select(job_needs).where(job_needs.c.hash.in_(hashes)))}


def save_job_needs(needs):
    with engine.begin() as c:
        for key, skills in needs.items():
            c.execute(job_needs.delete().where(job_needs.c.hash == key))
            c.execute(job_needs.insert().values(hash=key, skills=skills))


def create_conversation(user, title):
    cid = str(uuid.uuid4())
    with engine.begin() as c:
        c.execute(conversations.insert().values(id=cid, user_id=user["id"], user_email=user["email"], title=title[:80]))
    return cid


def get_conversation(cid, user_id):
    """Returns the conversation only if it belongs to this user."""
    return row(select(conversations).where(conversations.c.id == cid, conversations.c.user_id == user_id))


def list_conversations(user_id):
    c = conversations.c
    return rows(select(c.id, c.title, c.updated_at).where(c.user_id == user_id).order_by(c.updated_at.desc()).limit(100))


def delete_conversation(cid):
    with engine.begin() as c:
        ids = select(messages.c.id).where(messages.c.conversation_id == cid)
        c.execute(feedback.delete().where(feedback.c.message_id.in_(ids)))
        c.execute(usage.delete().where(usage.c.conversation_id == cid))
        c.execute(messages.delete().where(messages.c.conversation_id == cid))
        c.execute(conversations.delete().where(conversations.c.id == cid))


def rename_conversation(cid, title):
    with engine.begin() as c:
        c.execute(conversations.update().where(conversations.c.id == cid).values(title=title[:80]))


def set_summary(cid, summary, upto):
    with engine.begin() as c:
        c.execute(conversations.update().where(conversations.c.id == cid).values(summary=summary, summary_upto=upto))


def add_message(cid, role, body, jobs=None):
    with engine.begin() as c:
        mid = c.execute(messages.insert().values(conversation_id=cid, role=role, text=body, jobs=jobs)).inserted_primary_key[0]
        c.execute(conversations.update().where(conversations.c.id == cid).values(updated_at=now()))
    return mid


def get_messages(cid):
    return rows(select(messages).where(messages.c.conversation_id == cid).order_by(messages.c.id))


def get_owned_message(mid, user_id):
    return row(select(messages).join(conversations).where(
        messages.c.id == mid, messages.c.role == "assistant", conversations.c.user_id == user_id))


def set_category(mid, category):
    with engine.begin() as c:
        c.execute(messages.update().where(messages.c.id == mid).values(category=category))


def messages_since(user_id, seconds):
    q = select(func.count()).select_from(messages.join(conversations)).where(
        conversations.c.user_id == user_id, messages.c.role == "user",
        messages.c.created_at > now() - timedelta(seconds=seconds))
    with engine.connect() as c:
        return c.execute(q).scalar()


def get_profile(user_id):
    found = row(select(profiles).where(profiles.c.user_id == user_id))
    return found["data"] if found else None


def save_profile(user_id, data):
    with engine.begin() as c:
        c.execute(profiles.delete().where(profiles.c.user_id == user_id))
        c.execute(profiles.insert().values(user_id=user_id, data=data))


def delete_profile(user_id):
    with engine.begin() as c:
        c.execute(profiles.delete().where(profiles.c.user_id == user_id))


def save_feedback(mid, source, value):
    with engine.begin() as c:
        c.execute(feedback.delete().where(feedback.c.message_id == mid, feedback.c.source == source))
        c.execute(feedback.insert().values(message_id=mid, source=source, value=value))


def save_usage(cid, mid, calls):
    if calls:
        with engine.begin() as c:
            c.execute(usage.insert(), [{**call, "conversation_id": cid, "message_id": mid} for call in calls])


def conversation_feedback(cid):
    return rows(select(feedback).join(messages).where(messages.c.conversation_id == cid))


def conversation_usage(cid):
    return rows(select(usage).where(usage.c.conversation_id == cid).order_by(usage.c.id))


def unlabelled(limit):
    return rows(select(messages).where(messages.c.role == "assistant", messages.c.category.is_(None))
                .order_by(messages.c.id.desc()).limit(limit))


def totals(calls):
    return {"input": sum(u["input_tokens"] for u in calls), "output": sum(u["output_tokens"] for u in calls),
            "cached": sum(u["cached_tokens"] for u in calls), "cost": sum(u["cost_usd"] for u in calls)}
