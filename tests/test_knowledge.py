import re

from app import db, knowledge


def test_parts_are_small_and_nothing_is_lost():
    parts = knowledge.split(knowledge.FULL_TEXT)
    assert max(map(knowledge.tokens, parts)) < 450 and all(p.startswith("[") for p in parts)
    joined = "\n".join(parts)
    start = knowledge.FULL_TEXT.index("1.  About Alumnx AI Labs")
    lost = [line for line in knowledge.FULL_TEXT[start:].splitlines()
            if line.strip() and line.strip() not in joined and not re.match(r"\s*\d(\.\d|\.)\s", line)]
    assert lost == []


def test_each_week_is_its_own_part():
    parts = knowledge.split(knowledge.FULL_TEXT)
    for week in range(1, 7):
        found = [p for p in parts if re.search(rf"^\s*Week {week}$", p, re.M)]
        assert len(found) == 1 and len(re.findall(r"^\s*Week \d$", found[0], re.M)) == 1


def test_only_changed_parts_are_embedded_again(user, gemini, monkeypatch):
    total = len(db.kb_hashes())
    assert knowledge.index() == (total, 0)
    monkeypatch.setattr(knowledge, "FULL_TEXT", knowledge.FULL_TEXT.replace("20+ year career", "21+ year career"))
    assert knowledge.index() == (total, 1)
    assert len(db.kb_hashes()) == total  # the old part is gone
