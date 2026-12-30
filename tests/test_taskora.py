"""Tests run without a Gemini key: a scripted model stands in for Gemini, but the ADK workflow is real."""
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from google.adk.models import BaseLlm, LlmResponse
from google.genai import types

from eval.run_eval import score
from taskora import dates, notion, pipeline, text
from taskora.api import create_app
from taskora.store import Store

THU = date(2026, 6, 25)
TALK = "Priya: Maya, are the kits ready?\nMaya: I will deliver the asset kits to Alex by tomorrow.\nAlex: Someone should write {release} notes."


def task(name="Deliver the asset kits to Alex", owner="Maya", quote="I will deliver the asset kits to Alex by tomorrow",
         deadline="by tomorrow", priority="High"):
    return {"task": name, "quote": quote, "owner": owner, "deadline_phrase": deadline, "priority": priority, "priority_reason": "It blocks Alex"}


class ScriptedModel(BaseLlm):
    replies: list = []
    prompts: list = []

    async def generate_content_async(self, llm_request, stream=False):
        self.prompts.append(str(llm_request.config.system_instruction))
        reply = self.replies[len(self.prompts) - 1]
        if isinstance(reply, Exception):
            raise reply
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps(reply))]))


def script(*tasks):
    plan = {"tasks": list(tasks)}
    return [{"items": [{"task": t["task"], "quote": t["quote"]} for t in tasks]}, plan, plan]


@pytest.fixture
def client(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "NOTION_TOKEN", "NOTION_DATA_SOURCE_ID"):
        monkeypatch.delenv(key, raising=False)

    def make(replies=None):
        model = ScriptedModel(model="scripted", replies=replies, prompts=[]) if replies else None
        c = TestClient(create_app(Store(str(tmp_path / "t.db")), model))
        c.model = model
        return c

    return make


def submit(c, **extra):
    return c.post("/api/meetings", json={"title": "Sync", "meeting_date": "2026-06-25", "transcript": TALK, **extra})


@pytest.mark.parametrize("phrase, expected", [
    ("by tonight", THU), ("end of day", THU), ("by tomorrow afternoon", date(2026, 6, 26)),
    ("by Friday", date(2026, 6, 26)), ("on Thursday", date(2026, 7, 2)), ("next Monday", date(2026, 6, 29)),
    ("by next week", date(2026, 7, 2)), ("in two weeks", date(2026, 7, 9)), ("by 12 July", date(2026, 7, 12)),
    ("July 12th", date(2026, 7, 12)), ("by 5 January", date(2027, 1, 5)), ("2026-08-01", date(2026, 8, 1)),
    ("31 February", None), ("before launch", None), ("maybe 3 weeks of work", None), (None, None),
])
def test_deadlines(phrase, expected):
    assert dates.resolve(phrase, THU) == expected


def test_text_helpers():
    assert text.speakers(TALK) == ["Alex", "Maya", "Priya"]
    assert text.quote_in("i will deliver the asset kits, to alex", TALK)
    assert not text.quote_in("I will deliver everything", TALK)
    assert text.same_task("Design the promotional banners", "Design promotional banner")
    assert not text.same_task("Write the privacy policy", "Write the release notes")


def test_agents_run_in_order_and_see_each_others_work(client):
    c = client(script(task()))
    body = submit(c).json()
    got = body["tasks"][0]
    assert (got["owner"], got["due_date"], got["priority"], got["needs_review"]) == ("Maya", "2026-06-26", "High", [])
    extract, plan, review = c.model.prompts
    assert "find commitments" in extract
    assert "Deliver the asset kits" in plan and '"Maya"' in plan and "{release}" in plan
    assert "check a task plan" in review and "It blocks Alex" in review


def test_unsupported_answers_are_flagged_not_trusted(client):
    c = client(script(task(quote="Maya promised a pony", owner="Bob", deadline="before launch")))
    got = submit(c).json()["tasks"][0]
    assert got["owner"] is None and got["due_date"] is None and len(got["needs_review"]) == 4


def test_repeats_are_dropped_within_and_across_meetings(client):
    twice = script(task(), task(name="Deliver asset kits to Alex"))
    c = client(twice + twice)
    assert len(submit(c).json()["tasks"]) == 1
    second = submit(c).json()
    assert second["tasks"] == [] and len(second["already_tracked"]) == 1
    assert len(c.get("/api/tasks").json()) == 1


def test_ai_failure_stores_nothing_and_hides_details(client):
    c = client([RuntimeError("secret-key-123")])
    r = submit(c)
    assert r.status_code == 502 and "secret" not in r.text
    assert c.get("/api/tasks").json() == []


def test_missing_key_and_bad_input(client):
    c = client()
    assert submit(c).status_code == 503
    assert c.get("/api/health").json()["ai_ready"] is False
    assert c.post("/api/meetings", json={"transcript": "short"}).status_code == 422


def test_editing_and_csv(client):
    c = client(script(task(name="=HYPERLINK(1)", owner=None)))
    submit(c)
    assert c.patch("/api/tasks/1", json={"owner": "Alex", "status": "Done", "reviewed": True}).json()["needs_review"] == []
    assert c.patch("/api/tasks/1", json={"status": "Nope"}).status_code == 422
    assert c.patch("/api/tasks/1", json={"status": None}).status_code == 422
    assert c.patch("/api/tasks/99", json={"status": "Done"}).status_code == 404
    csv = c.get("/api/tasks.csv").text
    assert "'=HYPERLINK(1)" in csv and "Alex" in csv


def test_audio_is_transcribed_then_processed(client, monkeypatch):
    async def fake(audio, mime):
        return TALK
    monkeypatch.setattr(pipeline, "transcribe", fake)
    c = client(script(task()))
    r = c.post("/api/meetings/audio", files={"file": ("a.mp3", b"x", "audio/mpeg")}, data={"meeting_date": "2026-06-25"})
    assert r.status_code == 201 and r.json()["tasks"][0]["owner"] == "Maya"
    assert c.post("/api/meetings/audio", files={"file": ("a.txt", b"x", "text/plain")}).status_code == 415


def test_notion_is_never_faked(client):
    c = client(script(task()))
    submit(c)
    assert c.post("/api/tasks/1/notion").status_code == 503
    assert c.get("/api/tasks").json()[0]["notion_url"] is None


async def test_notion_request_and_error(monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "t")
    monkeypatch.setenv("NOTION_DATA_SOURCE_ID", "ds")
    t = {**task(), "due_date": "2026-06-26", "status": "Pending"}
    seen = {}

    def ok(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"url": "https://notion.so/x"})

    assert await notion.create(t, httpx.MockTransport(ok)) == "https://notion.so/x"
    assert seen["parent"]["data_source_id"] == "ds" and seen["properties"]["Due"]["date"]["start"] == "2026-06-26"
    with pytest.raises(notion.NotionError):
        await notion.create(t, httpx.MockTransport(lambda r: httpx.Response(400, json={"message": "bad"})))


def test_scorer_catches_the_original_notebooks_mistakes():
    expected = json.loads((Path(__file__).parent.parent / "eval/expected.json").read_text())["tasks"]
    notebook = [
        {"task": "Deliver the complete UI style asset kits", "owner": "Alex", "due_date": "2026-06-26", "priority": "Medium"},
        {"task": "Draft promotional marketing banners", "owner": "Maya", "due_date": "2026-07-12", "priority": "Medium"},
        {"task": "Finalize the promotional banners", "owner": "Maya", "due_date": "2026-07-12", "priority": "Medium"},
    ]
    r = score(notebook, expected)
    assert r["duplicates"] == 1 and r["rows"][1]["owner"] is False and r["rows"][1]["priority"] is False
