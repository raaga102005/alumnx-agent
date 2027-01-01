"""All settings come from environment variables, so no key is ever in the code."""
import os

from dotenv import load_dotenv

load_dotenv()

ON_VERCEL = bool(os.getenv("VERCEL"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# The key from the FDE Talent Hunt. It works only through the organisers' server. Used first when it is set.
HUNT_KEY = os.getenv("GEMINI_FDE_TALENT_HUNT_KEY", "").strip()
HUNT_URL = os.getenv("GEMINI_FDE_TALENT_HUNT_URL") or "https://fde-talent-hunt-geminikeys.onrender.com"
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.1-flash-lite"
# Tried in this order when the main model is busy or over its limit.
GEMINI_BACKUPS = [m.strip() for m in os.getenv("GEMINI_BACKUPS", "gemini-3.5-flash-lite").split(",") if m.strip()]
ALUMNX_MCP_URL = os.getenv("ALUMNX_MCP_URL", "")
DATABASE_URL = os.getenv("DATABASE_URL") or "sqlite:///local.db"
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_PUBLISHABLE_KEY", "")
ADMIN_EMAILS = {e.strip().lower() for e in os.getenv("ADMIN_EMAILS", "").split(",") if e.strip()}
DEV_LOGIN = os.getenv("DEV_LOGIN") == "1" and not ON_VERCEL
SESSION_SECRET = os.getenv("SESSION_SECRET") or ("local-only-secret" if DEV_LOGIN else "")

if not SESSION_SECRET:
    raise RuntimeError("Set SESSION_SECRET (or DEV_LOGIN=1 on your own computer). See .env.example.")
if ON_VERCEL and DATABASE_URL.startswith("sqlite"):
    raise RuntimeError("Set DATABASE_URL to your Supabase connection string on Vercel.")
