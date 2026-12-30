"""The Alumnx document: split by its headings, stored in the vector database, searched for each question."""
import hashlib
import logging
import re
from pathlib import Path

from . import db, llm

log = logging.getLogger(__name__)
FULL_TEXT = (Path(__file__).parent / "knowledge_base.txt").read_text(encoding="utf-8")
LONG = 350  # a section longer than this is cut
SHORT = 200  # neighbours are joined only up to this size; bigger parts hid small facts from the search
TOP = 8  # parts sent to Gemini for each question. In trials this found the right part for 61 of 63

SECTION = re.compile(r"\d\.\s{2,}(\S.*)")  # 3.  Our programs and curriculum
SUBSECTION = re.compile(r"\d\.\d\s{2,}(\S.*)")  # 3.1  AI FDE Accelerator
SMALL_HEADING = re.compile(r"[A-Z][^.:|\t“]{3,60}")  # The two plans
WEEK_ROW = re.compile(r"\s*Week \d")  # a row of the curriculum table


def tokens(text):
    return len(text) // 4  # close enough for sizing


def _is_small_heading(line, following):
    # A line followed by an indented one is a table header, not a heading.
    return SMALL_HEADING.fullmatch(line) and not following.startswith("\t") and not re.search(r"\d{2}|  ", line)


def _pieces(text):
    """Yields (section, piece), cutting only at headings, table rows for a week, or line ends in long sections."""
    section = subsection = heading = ""
    current = []
    lines = [line.rstrip() for line in text.replace("\ufeff", "").splitlines()]

    def piece():
        body = "\n".join(current)
        current.clear()
        return " > ".join(s for s in (section, subsection) if s), f"{heading}\n{body}" if heading else body

    for line, following in zip(lines, lines[1:] + [""]):
        new_section, new_subsection = SECTION.fullmatch(line.strip()), SUBSECTION.fullmatch(line.strip())
        small = _is_small_heading(line, following)
        too_long = tokens("\n".join(current)) > LONG and not line.startswith("\t")
        if current and section and (new_section or new_subsection or small or too_long or WEEK_ROW.fullmatch(line)):
            yield piece()
        if new_section:
            section, subsection, heading = new_section[1], "", ""
        elif new_subsection:
            subsection, heading = new_subsection[1], ""
        elif small:
            heading = line.strip()
        elif section and line.strip():  # the cover page before section 1 repeats what follows
            current.append(line)
    if current:
        yield piece()


def split(text):
    """Returns the parts. Small neighbours in the same section are joined; weeks stay separate."""
    parts = []
    for section, body in _pieces(text):
        last = parts[-1] if parts else None
        has_week = re.search(r"^\s*Week \d$", body, re.M)
        if last and last["section"] == section and not has_week and not last["week"] \
                and tokens(last["text"] + body) <= SHORT:
            last["text"] += "\n" + body
        else:
            parts.append({"section": section, "text": body, "week": bool(has_week)})
    return [f"[{p['section']}]\n{p['text']}" for p in parts]


def index():
    """Stores the current document. Only new or changed parts are sent to Gemini. Returns (parts, newly embedded)."""
    parts = {hashlib.sha256(p.encode()).hexdigest(): p for p in split(FULL_TEXT)}
    known = db.kb_hashes()
    new = [h for h in parts if h not in known]
    vectors = llm.embed("indexing", [], [parts[h] for h in new], "RETRIEVAL_DOCUMENT") if new else []
    db.save_kb(list(parts), [{"hash": h, "text": parts[h], "embedding": v} for h, v in zip(new, vectors)])
    return len(parts), len(new)


def find(question, previous, calls):
    """Returns the parts closest in meaning to the question. A follow-up also searches together with the previous question."""
    queries = [question] + ([f"{previous}\n{question}"] if previous else [])
    try:
        ranked = [db.nearest_kb(v, TOP) for v in llm.embed("knowledge search", calls, queries, "RETRIEVAL_QUERY")]
    except Exception as e:
        log.error("Knowledge search failed: %s", type(e).__name__)
        ranked = []
    # Takes the best of each search in turn, without repeats.
    best = list(dict.fromkeys(part for same_rank in zip(*ranked) for part in same_rank))[:TOP]
    if not best:  # a dearer answer is better than none
        log.warning("Sending the whole Knowledge Base")
        return FULL_TEXT
    return "\n\n".join(best)
