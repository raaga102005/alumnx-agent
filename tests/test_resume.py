import pytest

from app import db, jobs, resume
from tests import fakes


def upload(user, data, name="cv.pdf"):
    cid = user.post("/api/conversations").json()["id"]
    return user.post(f"/api/conversations/{cid}/resume", files={"file": (name, data)})


@pytest.mark.parametrize("data,name", [(fakes.resume_pdf(), "cv.pdf"), (fakes.resume_docx(), "cv.docx")])
def test_upload_gives_ranked_jobs(user, data, name):
    r = upload(user, data, name)
    assert r.status_code == 200, r.text
    reply = r.json()["messages"][-1]
    assert [j["title"] for j in reply["jobs"]] == ["Python Developer", "AI Engineer"]  # re-ranked, poor fit dropped
    assert reply["jobs"][0]["score"] == 88 and reply["jobs"][0]["why"] == "You have Python, SQL and FastAPI, which this job needs."
    assert reply["jobs"][0]["missing"] == "Prompt engineering"  # Gemini claimed it, but it is not in the resume
    assert {s["stage"] for s in reply["usage"]["stages"]} == {"resume reading", "job reading", "job ranking"}


def test_contacts_never_leave_and_nothing_raw_is_stored(user, gemini):
    upload(user, fakes.resume_pdf(), "Asha Example.pdf")
    sent = str(gemini.requests) + str(fakes.portal_calls)
    stored = str(db.rows(db.profiles.select())) + str(db.rows(db.messages.select()))
    for private in ("asha.cv@example.org", "98765"):
        assert private not in sent and private not in stored
    assert "Asha" not in stored


def test_contact_removal_keeps_years():
    out = resume.remove_contacts("a.b@c.co.in +91 98765 43210 (040) 2345-6789 2019-2023 worked 2021 - 2024")
    assert out.count("[phone]") == 2 and "[email]" in out and "2019-2023" in out and "2021 - 2024" in out


@pytest.mark.parametrize("data,name,message", [
    (b"hello" * 50, "cv.txt", "PDF or a Word"), (b"%PDF-broken", "cv.pdf", "could not"),
    (fakes.resume_pdf("hi"), "scan.pdf", "text version"), (b"%PDF-" + b"0" * (4 * 1024 * 1024 + 1), "big.pdf", "too big")])
def test_bad_files_are_explained(user, data, name, message):
    r = upload(user, data, name)
    assert r.status_code == 400 and message in r.json()["detail"]


def test_not_a_resume(user):
    r = upload(user, fakes.resume_pdf("A recipe for lemon rice with peanuts and curry leaves. " * 5))
    assert "does not look like a resume" in r.json()["messages"][-1]["text"]
    assert user.get("/api/me").json()["resume"] is None


def test_saved_profile_is_used_later_and_can_be_deleted(user, chat):
    upload(user, fakes.resume_pdf())
    assert chat("find jobs that suit me").json()["messages"][-1]["jobs"][0]["title"] == "Python Developer"
    user.delete("/api/resume")
    assert not chat("find jobs that suit me").json()["messages"][-1]["jobs"]


def test_post_job_is_blocked(gemini):
    with pytest.raises(jobs.JobsError):
        jobs.search([("post_job", "x")])
    assert fakes.portal_calls == []


def test_unsafe_links_are_dropped(gemini):
    assert all(j["link"].startswith("https://") for j in jobs.search([("search_jobs_by_resume", "x")]))


def test_real_portal_format_is_understood():
    text = """Here are jobs matching "AI Engineer":

1. **Senior AI/ML Engineer**
   Mode: office | Location: Bengaluru, India | India | Experience: 10+ yrs
   Apply: https://alumnx.com/jobs/8dd0c91d

2. **Forward Deployed Engineer \u2013 Agentic AI** at PRISM
   Experience: Fresher | Location: Gurugram, India | Skills: Python, LangChain
   Apply: https://alumnx.com/jobs/c82517c3"""
    first, second = jobs.parse(text)
    assert first["title"] == "Senior AI/ML Engineer" and first["location"] == "Bengaluru, India"
    assert first["experience"] == "10+ yrs" and first["company"] == ""
    assert second["company"] == "PRISM" and second["skills"] == "Python, LangChain"
    assert second["link"] == "https://alumnx.com/jobs/c82517c3"
    assert jobs.parse("No jobs found.") == []


def test_jobs_are_still_shown_when_scoring_fails(user, gemini):
    gemini.no_ranking = True
    reply = upload(user, fakes.resume_pdf()).json()["messages"][-1]
    assert len(reply["jobs"]) == 3 and reply["jobs"][0]["score"] == ""
    assert "could not score" in reply["text"]


def test_unscored_jobs_are_not_called_a_fit(user, gemini):
    upload(user, fakes.resume_pdf())
    gemini.no_ranking = True
    cid = user.post("/api/conversations").json()["id"]
    user.post(f"/api/conversations/{cid}/messages", json={"text": "Find AI Engineer jobs"})
    assert "NOT compared" in str(gemini.requests)


def test_follow_up_sees_missing_skills(user, gemini):
    upload(user, fakes.resume_pdf())
    cid = user.get("/api/conversations").json()[0]["id"]
    user.post(f"/api/conversations/{cid}/messages", json={"text": "Which skill should I learn first?"})
    assert "skills to build: Prompt engineering" in str(gemini.requests[-1][0])


def test_resume_is_used_when_the_keyword_finds_nothing(user, chat, gemini):
    assert not chat("find plumber jobs").json()["messages"][-1]["jobs"]  # no resume yet, so nothing to fall back on
    upload(user, fakes.resume_pdf())
    assert chat("find plumber jobs").json()["messages"][-1]["jobs"][0]["title"] == "Python Developer"
    assert "Nothing matched the words" in str(gemini.requests[-1])


def test_each_job_is_read_only_once(user):
    upload(user, fakes.resume_pdf())
    again = upload(user, fakes.resume_pdf()).json()["messages"][-1]
    # The fake jobs have no description, so they are read again. Real ones have one and are saved.
    assert "job reading" in {s["stage"] for s in again["usage"]["stages"]}
    found = [{"title": "AI Engineer", "skills": "", "description": "Build agents"}]
    calls = []
    jobs.add_needs(found, calls)
    jobs.add_needs(found, calls)
    assert len(calls) == 1 and found[0]["needs"] == fakes.NEEDS["AI Engineer"]


@pytest.mark.parametrize("asked,years,score", [
    ("3-7 yrs", 3, 100), ("3-7 yrs", 2, 70), ("10+ yrs", 3, 0), ("2+ yrs", 9, 100), ("3-7 yrs", 9, 70),
    ("Fresher", 0.5, 100), ("Fresher", 12, 40), ("", 5, 60)])
def test_experience_is_scored_by_code(asked, years, score):
    assert jobs.experience_score(asked, years) == score
