"""Stand-ins for Gemini and the Alumnx Jobs portal, so tests need no keys and cost nothing.
The jobs portal is a real MCP server running in memory; its jobs are made up."""
import io
import json
import re
import zlib

import docx
from fpdf import FPDF
from google.genai import errors, types
from mcp.server import MCPServer

RESUME = """Asha Example
asha.cv@example.org | +91 98765 43210 | 2019-2023
Python developer with 3 years of experience.
Skills: Python, FastAPI, SQL, JavaScript, LangChain
Work: Backend Developer at Sample Soft, 2021 to 2024
Education: B.Tech in Computer Science"""
PROFILE = {"is_resume": True, "headline": "Python developer, 3 years", "skills": ["Python", "FastAPI", "SQL"],
           "years_experience": 3, "roles": ["Backend Developer"], "education": ["B.Tech Computer Science"],
           "job_titles": ["Python Developer", "AI Engineer"]}
JOBS = [
    {"title": "Data Entry Clerk", "company": "Dummy Corp", "location": "Pune", "url": "https://alumnx.com/jobs/1", "description": "Typing"},
    {"title": "AI Engineer", "company": "Sample AI", "location": "Hyderabad", "url": "https://alumnx.com/jobs/2", "description": "Python, LangChain"},
    {"title": "Python Developer", "company": "Test Labs", "location": "Remote", "url": "https://alumnx.com/jobs/3", "description": "Python, FastAPI"},
    {"title": "Bad Link", "company": "Nope", "location": "", "url": "javascript:alert(1)", "description": ""},
]
NEEDS = {"Data Entry Clerk": ["Typing"], "AI Engineer": ["Python", "LangGraph", "Prompt engineering"],
         "Python Developer": ["Python", "SQL", "FastAPI", "Prompt engineering"]}
portal_calls = []


def as_portal_text(jobs):
    """Copies the real portal's answer format, seen on 29 Dec 2026."""
    return "Here are jobs:\n\n" + "\n\n".join(
        f"{i}. **{j['title']}** at {j['company']}\n   Experience: 2+ yrs | Location: {j['location']}, India | India | Skills: Python, SQL\n"
        f"   Apply: {j['url']}" for i, j in enumerate(jobs, 1))


def portal():
    server = MCPServer("Alumnx Jobs stand-in")

    @server.tool()
    def search_jobs_by_keyword(keyword: str) -> str:
        portal_calls.append(("keyword", keyword))
        return as_portal_text([j for j in JOBS if keyword.lower() in j["title"].lower()])

    @server.tool()
    def search_jobs_by_resume(resumeText: str, topN: int = 10) -> str:
        portal_calls.append(("resume", resumeText))
        return as_portal_text(JOBS)

    @server.tool()
    def post_job(title: str) -> str:
        portal_calls.append(("POST_JOB", title))
        return "posted"

    return server


class FakeGemini:
    """Answers like Gemini would, in the real response format. `requests` records what it was sent."""

    def __init__(self):
        self.models, self.requests, self.broken, self.no_ranking = self, [], False, False
        self.no_search, self.embedded = False, 0

    def generate_content(self, model, contents, config):
        if self.broken is True or self.broken == model:
            raise errors.ServerError(503, {"error": {"message": "busy"}})
        self.requests.append((contents, config))
        part = types.Part(text=self._text(contents, config))
        if part.text == "CALL_KEYWORD":
            part = types.Part(function_call=types.FunctionCall(name="search_jobs_by_keyword", args={"keyword": "AI Engineer"}))
        elif part.text == "CALL_NOTHING":
            part = types.Part(function_call=types.FunctionCall(name="search_jobs_by_keyword", args={"keyword": "Plumber"}))
        elif part.text == "CALL_RESUME":
            part = types.Part(function_call=types.FunctionCall(name="search_jobs_by_resume", args={}))
        return types.GenerateContentResponse(
            candidates=[types.Candidate(content=types.Content(role="model", parts=[part]))],
            usage_metadata=types.GenerateContentResponseUsageMetadata(
                prompt_token_count=1000, cached_content_token_count=400, candidates_token_count=80, thoughts_token_count=20))

    def embed_content(self, model, contents, config):
        """Texts that share words get similar numbers, a rough copy of a real embedding."""
        if self.broken is True or self.no_search:
            raise errors.ServerError(503, {"error": {"message": "busy"}})
        out = []
        contents = contents if isinstance(contents, list) else [contents]
        for content in contents:
            values = [0.01] * 768
            for word in re.findall(r"[a-z0-9]{3,}", content.lower()):
                values[zlib.crc32(word.encode()) % 768] += 1
            out.append(types.ContentEmbedding(values=values))
        self.embedded += len(contents)
        return types.EmbedContentResponse(embeddings=out)

    def _text(self, contents, config):
        schema = config.response_json_schema
        if schema and "is_resume" in schema.get("properties", {}):
            return json.dumps({**PROFILE, "is_resume": "Skills" in contents})
        if schema and schema["type"] == "array":  # the skills each job needs
            titles = [line for line in contents.splitlines() if line.startswith("[")]
            out = [{"job": i, "skills": next(v for k, v in NEEDS.items() if k in line)} for i, line in enumerate(titles)]
            return json.dumps(out + [{**out[0], "job": 99}])  # 99 is a job that does not exist
        if schema and "roles" in schema.get("properties", {}):
            if self.no_ranking:
                raise errors.ServerError(503, {"error": {"message": "busy"}})
            skills, titles = [re.findall(r"(?m)^\[(\d+)\] (.+)", part) for part in contents.split("<jobs>")]
            # Claims every skill is there and "proves" it with its own name, as a careless model would.
            return json.dumps({"skills": [{"skill": int(i), "proof": name, "level": "has"} for i, name in skills],
                               "roles": [{"job": int(i), "role": "different" if "Entry" in t else "same"} for i, t in titles]})
        if schema:
            last = contents.lower().split("user:")[-1]
            mood = "happy" if "thanks" in last else "not_happy" if "useless" in last else "neutral"
            return json.dumps({"category": "Programs and fees" if "cost" in last else "Other", "sentiment": mood})
        if isinstance(contents, str):
            return "The user is a Python developer who asked many questions."
        last = contents[-1].parts[0]
        if last.function_response:
            return "I found some jobs for you." if "jobs" in last.function_response.response else "Sorry, that did not work."
        text = last.text.lower()
        if "suit me" in text:
            return "CALL_RESUME"
        if "plumber" in text:
            return "CALL_NOTHING"
        if "job" in text:
            return "CALL_KEYWORD"
        if "cost" in text:
            return "The Standard plan is ₹20,060 including GST.\nSource: The two plans"
        return "I don't have that in the Alumnx Knowledge Base."


def resume_pdf(text=RESUME):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.multi_cell(0, 8, text)
    return bytes(pdf.output())


def resume_docx(text=RESUME):
    out, document = io.BytesIO(), docx.Document()
    document.add_paragraph(text[:150])
    document.add_table(1, 1).rows[0].cells[0].text = text[150:]
    document.save(out)
    return out.getvalue()
