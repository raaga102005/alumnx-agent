"""The only place that talks to Gemini, so every call's tokens and cost are always recorded."""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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


HUNT, OWN = "talent hunt", "own"  # the two keys the app can use


def _keys():
    """The talent hunt key comes first. Your own Gemini key takes over if it fails or its budget is used up."""
    return ([HUNT] if config.HUNT_KEY else []) + ([OWN] if config.GEMINI_API_KEY or not config.HUNT_KEY else [])


@lru_cache
def _new_client(key):
    value = config.HUNT_KEY if key == HUNT else config.GEMINI_API_KEY
    if not value:
        raise RuntimeError("GEMINI_API_KEY is not set")
    return genai.Client(api_key=value, http_options=types.HttpOptions(
        base_url=config.HUNT_URL if key == HUNT else None, timeout=20_000, retry_options=types.HttpRetryOptions(attempts=1)))


_client_lock = threading.Lock()


def client(key=OWN):
    with _client_lock:  # without this, simultaneous first requests make several clients and all but one get closed
        return _new_client(key)


_busy_until = {}  # (key, model) -> time; skips one that just failed, so users do not wait for it again
RETRY_WAIT = 2  # seconds before trying briefly busy models once more


def _pause(e):
    """How long to skip a model. Overload passes in seconds; a used-up quota does not."""
    code = getattr(e, "code", None)
    if code == 429:
        return 600 if "PerDay" in str(e) or "budget" in str(e).lower() else 30
    return 5 if code in (502, 503) else 60


def _try(models, call):
    """Tries every model on the first key, then on the next, then the briefly busy ones again. Returns (response, model used)."""
    routes = [(key, model) for key in _keys() for model in models]
    queue = [r for r in routes if _busy_until.get(r, 0) < time.time()] or routes
    for last_round in (False, True):
        overloaded, skip = [], set()
        for key, model in queue:
            if key in skip:
                continue
            try:
                return call(client(key), model), model
            except (errors.APIError, httpx.TransportError) as e:
                problem, code = e, getattr(e, "code", None)
                log.warning("%s with the %s key failed (%s %s)", model, key, type(e).__name__, code)
                if code in (400, 401, 403):  # our mistake or a bad key: another model on this key will not help
                    skip.add(key)
                    continue
                failed = [(key, model)]
                if key == HUNT and code is None:  # their server did not answer, so no model on it will
                    skip.add(key)
                    failed = [r for r in routes if r[0] == key]
                _busy_until.update(dict.fromkeys(failed, time.time() + _pause(e)))
                if code in (502, 503):  # fails fast, so a second try is cheap
                    overloaded.append((key, model))
        if last_round or not overloaded:
            raise problem
        time.sleep(RETRY_WAIT)
        queue = overloaded


def _call(contents, options):
    models = list(dict.fromkeys([config.GEMINI_MODEL, *config.GEMINI_BACKUPS]))
    return _try(models, lambda c, model: c.models.generate_content(model=model, contents=contents, config=options))


EMBEDDING_MODEL = "gemini-embedding-2"
EMBEDDING_SIZE = 768


def embed(stage, calls, texts, task):
    """Turns each text into numbers that represent its meaning, and adds the usage to `calls`."""
    options = types.EmbedContentConfig(task_type=task, output_dimensionality=EMBEDDING_SIZE,
                                       http_options=types.HttpOptions(timeout=10_000))

    def one(text):  # one text per call: the talent hunt server may join a list into a single vector
        return _try([EMBEDDING_MODEL], lambda c, model: c.models.embed_content(model=model, contents=text, config=options))[0]

    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(one, texts))
    inp = sum((r.usage_metadata and r.usage_metadata.prompt_token_count) or len(t) // 4 for r, t in zip(responses, texts))
    calls.append({"stage": stage, "model": EMBEDDING_MODEL, "input_tokens": inp, "cached_tokens": 0,
                  "output_tokens": 0, "cost_usd": cost(EMBEDDING_MODEL, inp, 0, 0)})
    return [r.embeddings[0].values for r in responses]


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
