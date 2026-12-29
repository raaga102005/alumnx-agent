"""Asks the real agent 30 questions with known answers. Needs GEMINI_API_KEY. Run: python -m evals.run
Five of them are not in the Knowledge Base: the agent must say so.
Questions start 4.5 seconds apart, because a free Gemini key allows only 15 a minute."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import agent, llm

UNKNOWN = "in the alumnx knowledge base"
START = time.time()


def check(numbered):
    number, item = numbered
    time.sleep(max(0, START + number * 4.5 - time.time()))
    ok, text, calls = ask(item)
    if text.startswith("error"):  # busy: one more try
        time.sleep(8)
        llm._busy_until.clear()
        ok, text, calls = ask(item)
    print(("PASS " if ok else "FAIL ") + item["q"] + ("" if ok else f"\n     got: {text}"), flush=True)
    return ok, text, calls


def ask(item):
    calls = []
    try:
        text, _ = agent.reply({"summary": "", "summary_upto": 0},
                              [{"id": 1, "role": "user", "text": item["q"], "jobs": None}], None, calls)
    except Exception as e:
        return False, f"error: {type(e).__name__} {getattr(e, 'code', '')}", calls
    said_unknown = "don't have" in text.lower().replace("’", "'") and UNKNOWN in text.lower()
    if item.get("unknown"):
        return said_unknown, text, calls
    return any(a.lower() in text.lower() for a in item["any"]), text, calls


if __name__ == "__main__":
    items = json.loads((Path(__file__).parent / "questions.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(check, enumerate(items)))
    calls = [c for _, _, cs in results for c in cs]
    print(f"\n{sum(ok for ok, _, _ in results)} of {len(items)} passed. "
          f"{sum(c['input_tokens'] + c['output_tokens'] for c in calls):,} tokens, ${sum(c['cost_usd'] for c in calls):.4f} estimated.")
