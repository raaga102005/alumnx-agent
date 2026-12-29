"""Sign-in. Supabase checks the password; we then keep a signed, http-only cookie."""
import httpx
from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import config

COOKIE, WEEK = "session", 7 * 24 * 3600
signer = URLSafeTimedSerializer(config.SESSION_SECRET, salt="login")


def _supabase(path, email, password):
    if not (config.SUPABASE_URL and config.SUPABASE_KEY):
        raise HTTPException(503, "Sign-in is not set up yet.")
    try:
        r = httpx.post(f"{config.SUPABASE_URL}/auth/v1/{path}", headers={"apikey": config.SUPABASE_KEY},
                       json={"email": email, "password": password}, timeout=15)
    except httpx.HTTPError:
        raise HTTPException(503, "Sign-in is not available right now. Please try again.")
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise HTTPException(400, data.get("msg") or data.get("error_description") or "Could not sign in.")
    return data


def login(email, password):
    if config.DEV_LOGIN:
        return {"id": "dev-" + email, "email": email}
    user = _supabase("token?grant_type=password", email, password)["user"]
    return {"id": user["id"], "email": user["email"].lower()}


def signup(email, password):
    """Returns the user, or None if they must first confirm their email."""
    if config.DEV_LOGIN:
        return login(email, password)
    data = _supabase("signup", email, password)
    if not data.get("access_token"):
        return None
    return {"id": data["user"]["id"], "email": data["user"]["email"].lower()}


def set_cookie(response: Response, user):
    response.set_cookie(COOKIE, signer.dumps(user), max_age=WEEK, httponly=True, samesite="lax", secure=config.ON_VERCEL)


def current_user(request: Request):
    try:
        user = signer.loads(request.cookies.get(COOKIE, ""), max_age=WEEK)
    except BadSignature:
        raise HTTPException(401, "Please sign in.")
    return {**user, "admin": user["email"] in config.ADMIN_EMAILS}


def admin_user(request: Request):
    user = current_user(request)
    if not user["admin"]:
        raise HTTPException(403, "Only the Alumnx team can open the dashboard.")
    return user
