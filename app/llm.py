"""The only place that talks to Gemini, so every call's tokens and cost are always recorded."""
import json
import logging
import threading
import time
from datetime import date
from functools import lru_cache

import httpx
from google import genai
from google.genai import errors, types

from . import config

log = logging.getLogger(__name__)

# US dollars per 1 million tokens: (from date, input, cached input, output). Output includes thinking.
# Source: ai.google.dev/gemini-api/docs/pricing, paid tier, checked 29 Dec 2026.
_FLASH = [(date(2000, 1, 1), 0.75, 0.075, 3.75), (date(2027, 1, 1), 1.50, 0.15, 7.50)]
PRICES = {
    "gemini-3.8-flash": _FLASH,
    "gemini-3.6-flash": _FLASH,
    "gemini-3.5-flash-lite": [(date(2000, 1, 1), 0.30, 0.03, 2.50)],
    "gemini-3.1-flash-lite": [(date(2000, 1, 1), 0.25, 0.025, 1.50)],
    "gemini-embedding-2": [(date(2000, 1, 1), 0.20, 0.20, 0)],
}


def cost(model, input_tokens, cached_tokens, output_tokens, day=None):
    # An unknown model is priced as Flash, so cost is never silently zero.
    price = [p for p in PRICES.get(model, _FLASH) if p[0] <= (day or date.today())][-1]
    fresh = input_tokens - cached_tokens
    return (fresh * price[1] + cached_tokens * price[2] + output_tokens * price[3]) / 1_000_000


@lru_cache
def _new_client():
    if not config.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set")
    return genai.Client(api_key=config.GEMINI_API_KEY, http_options=types.HttpOptions(
        timeout=20_000, retry_options=types.HttpRetryOptions(attempts=1)))


_client_lock = threading.Lock()


def client():
    with _client_lock:  # without this, simultaneous first requests make several clients and all but one get closed
        return _new_client()


_busy_until = {}  # model -> time; skips a model that just failed, so users do not wait for it again
RETRY_WAIT = 2  # seconds before trying briefly busy models once more


def _pause(e):
    """How long to skip a model. Overload passes in seconds; a used-up quota does not."""
    if getattr(e, "code", None) == 429:
        return 600 if "PerDay" in str(e) else 30
    return 5 if getattr(e, "code", None) == 503 else 60


def _call(contents, options):
    """Tries the main model, then the backups, then the briefly busy ones again. Returns (response, model used)."""
    models = list(dict.fromkeys([config.GEMINI_MODEL, *config.GEMINI_BACKUPS]))
    queue = [m for m in models if _busy_until.get(m, 0) < time.time()] or models
    for last_round in (False, True):
        overloaded = []
        for model in queue:
            try:
                return client().models.generate_content(model=model, contents=contents, config=options), model
            except (errors.APIError, httpx.TransportError) as e:
                code = getattr(e, "code", None)
                if code in (400, 401, 403):  # our mistake or a bad key: another model will not help
                    raise
                log.warning("%s failed (%s %s)", model, type(e).__name__, code)
                _busy_until[model] = time.time() + _pause(e)
                if code == 503:  # fails fast, so a second try is cheap
                    overloaded.append(model)
                problem = e
        if last_round or not overloaded:
            raise problem
        time.sleep(RETRY_WAIT)
        queue = overloaded


EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_SIZE = 768


def embed(stage, calls, texts, task):
    """Turns each text into numbers that represent its meaning, and adds the usage to `calls`."""
    response = client().models.embed_content(
        model=EMBEDDING_MODEL, contents=[types.Content(parts=[types.Part(text=t)]) for t in texts],
        config=types.EmbedContentConfig(task_type=task, output_dimensionality=EMBEDDING_SIZE,
                                        http_options=types.HttpOptions(timeout=10_000)))
    used = response.usage_metadata
    inp = (used and used.prompt_token_count) or sum(len(t) // 4 for t in texts)
    calls.append({"stage": stage, "model": EMBEDDING_MODEL, "input_tokens": inp, "cached_tokens": 0,
                  "output_tokens": 0, "cost_usd": cost(EMBEDDING_MODEL, inp, 0, 0)})
    return [e.values for e in response.embeddings]


def generate(stage, calls, contents, system, tools=None, schema=None, steady=False):
    """Runs one model call and adds its usage to `calls`. `steady` asks for the same answer to the same question."""
    options = {"temperature": 0, "seed": 1} if steady else {}
    if tools:
        options["tools"] = [types.Tool(function_declarations=tools)]
        options["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(disable=True)
    if schema:
        options.update(response_mime_type="application/json", response_json_schema=schema)
    response, model = _call(contents, types.GenerateContentConfig(
        system_instruction=system, thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW), **options))
    u = response.usage_metadata
    inp, cached = (u.prompt_token_count or 0), (u.cached_content_token_count or 0)
    out = (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
    calls.append({"stage": stage, "model": model, "input_tokens": inp, "cached_tokens": cached,
                  "output_tokens": out, "cost_usd": cost(model, inp, cached, out)})
    return response


def generate_json(stage, calls, prompt, system, schema, steady=False):
    return json.loads(generate(stage, calls, prompt, system, schema=schema, steady=steady).text)
