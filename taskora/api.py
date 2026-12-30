"""FastAPI backend and the web page."""
import csv
import io
import logging
import os
from datetime import date
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from . import notion, pipeline
from .models import Priority, Status
from .store import Store

load_dotenv()
log = logging.getLogger("taskora")
WEB = Path(__file__).resolve().parent.parent / "web" / "index.html"
MAX_AUDIO = 15 * 1024 * 1024
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
CSV_FIELDS = ["id", "meeting", "task", "owner", "due_date", "priority", "status", "needs_review", "quote"]


class MeetingIn(BaseModel):
    title: str = Field(default="Untitled meeting", min_length=1, max_length=200)
    meeting_date: date = Field(default_factory=date.today)
    roster: list[Name] = Field(default_factory=list, max_length=100, description="Defaults to the speakers found")
    transcript: str = Field(min_length=20, max_length=200_000)


class TaskPatch(BaseModel):
    task: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] = None
    owner: Name | None = None
    due_date: date | None = None
    priority: Priority = None
    status: Status = None
    reviewed: bool = Field(default=False, description="Clears the needs-review notes")


def create_app(store: Store | None = None, model=None) -> FastAPI:
    app = FastAPI(title="Taskora", description="Turns meeting transcripts into tracked tasks.")
    db = store or Store(os.getenv("TASKORA_DB", "taskora.db"))

    def need_key():
        if model is None and not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
            raise HTTPException(503, "GEMINI_API_KEY is not set. Add it to .env and restart.")

    def failed(e: Exception):
        log.error("pipeline failed: %s", e)
        return HTTPException(502, "The AI step failed. Try again in a minute; the server log has the details.")

    async def process(m: MeetingIn) -> dict:
        try:
            result = await pipeline.process(m.transcript, m.meeting_date, m.roster, db.open_tasks(), model)
        except pipeline.PipelineError as e:
            raise failed(e) from e
        meeting_id = db.add_meeting(m.title, m.meeting_date, m.transcript, result.tasks)
        return {
            "meeting_id": meeting_id,
            "speakers": result.speakers,
            "extracted": result.extracted,
            "already_tracked": result.already_tracked,
            "tasks": db.tasks(meeting_id),
        }

    def get(task_id: int) -> dict:
        if not (task := db.task(task_id)):
            raise HTTPException(404, "Task not found")
        return task

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(WEB)

    @app.get("/api/health")
    def health():
        ready = model is not None or bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
        return {"status": "ok", "ai_ready": ready, "notion_ready": notion.configured()}

    @app.post("/api/meetings", status_code=201)
    async def add_meeting(meeting: MeetingIn):
        need_key()
        return await process(meeting)

    @app.post("/api/meetings/audio", status_code=201)
    async def add_audio(
        file: Annotated[UploadFile, File()],
        title: Annotated[str, Form(min_length=1, max_length=200)] = "Untitled meeting",
        meeting_date: Annotated[date | None, Form()] = None,
    ):
        need_key()
        if not (file.content_type or "").startswith("audio/"):
            raise HTTPException(415, "Upload an audio file")
        audio = await file.read(MAX_AUDIO + 1)
        if len(audio) > MAX_AUDIO:
            raise HTTPException(413, "The recording must be under 15 MB")
        try:
            transcript = await pipeline.transcribe(audio, file.content_type)
        except pipeline.PipelineError as e:
            raise failed(e) from e
        if len(transcript) < 20:
            raise HTTPException(422, "Too little speech was found in the recording")
        meeting = MeetingIn(title=title, meeting_date=meeting_date or date.today(), transcript=transcript[:200_000])
        return {**await process(meeting), "transcript": transcript}

    @app.get("/api/tasks")
    def list_tasks():
        return db.tasks()

    @app.patch("/api/tasks/{task_id}")
    def edit_task(task_id: int, patch: TaskPatch):
        get(task_id)
        changes = patch.model_dump(mode="json", exclude_unset=True)
        if changes.pop("reviewed", False):
            changes["needs_review"] = []
        return db.update(task_id, changes)

    @app.post("/api/tasks/{task_id}/notion")
    async def send_to_notion(task_id: int):
        task = get(task_id)
        if task["notion_url"]:
            return task
        if not notion.configured():
            raise HTTPException(503, "Notion isn't set up. Add NOTION_TOKEN and NOTION_DATA_SOURCE_ID to .env.")
        try:
            return db.update(task_id, {"notion_url": await notion.create(task)})
        except notion.NotionError as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/api/tasks.csv")
    def export_csv():
        def safe(value):
            value = "; ".join(value) if isinstance(value, list) else "" if value is None else str(value)
            return "'" + value if value[:1] in "=+-@\t\r" and value else value  # stop spreadsheets running it as a formula

        out = io.StringIO()
        rows = csv.writer(out)
        rows.writerow(CSV_FIELDS)
        rows.writerows([safe(t[f]) for f in CSV_FIELDS] for t in db.tasks())
        return Response(out.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=tasks.csv"})

    return app
