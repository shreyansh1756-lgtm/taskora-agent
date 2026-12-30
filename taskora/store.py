"""SQLite storage for meetings and tasks."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date

from .models import Status, Task

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetings (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, meeting_date TEXT NOT NULL, transcript TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, meeting_id INTEGER NOT NULL REFERENCES meetings(id),
  task TEXT NOT NULL, quote TEXT NOT NULL, owner TEXT, deadline_phrase TEXT, due_date TEXT,
  priority TEXT NOT NULL, priority_reason TEXT NOT NULL, needs_review TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Pending', notion_url TEXT
);
"""
EDITABLE = {"task", "owner", "due_date", "priority", "status", "needs_review", "notion_url"}
SELECT = "SELECT t.*, m.title AS meeting FROM tasks t JOIN meetings m ON m.id = t.meeting_id"


class Store:
    def __init__(self, path: str):
        self.path = path
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def _row(row) -> dict:
        return {**dict(row), "needs_review": json.loads(row["needs_review"])}

    def add_meeting(self, title: str, day: date, transcript: str, tasks: list[Task]) -> int:
        with self._db() as db:
            meeting = db.execute(
                "INSERT INTO meetings (title, meeting_date, transcript) VALUES (?, ?, ?)", (title, day.isoformat(), transcript)
            ).lastrowid
            for t in tasks:
                d = t.model_dump(mode="json")
                d["needs_review"] = json.dumps(d["needs_review"])
                d["meeting_id"] = meeting
                db.execute(f"INSERT INTO tasks ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})", list(d.values()))
        return meeting

    def tasks(self, meeting_id: int | None = None) -> list[dict]:
        where, args = (" WHERE t.meeting_id = ?", [meeting_id]) if meeting_id else ("", [])
        with self._db() as db:
            return [self._row(r) for r in db.execute(f"{SELECT}{where} ORDER BY t.due_date IS NULL, t.due_date, t.id", args)]

    def task(self, task_id: int) -> dict | None:
        with self._db() as db:
            row = db.execute(f"{SELECT} WHERE t.id = ?", [task_id]).fetchone()
        return self._row(row) if row else None

    def open_tasks(self) -> list[tuple[str, str | None]]:
        return [(t["task"], t["owner"]) for t in self.tasks() if t["status"] != Status.done.value]

    def update(self, task_id: int, changes: dict) -> dict | None:
        changes = {k: json.dumps(v) if k == "needs_review" else v for k, v in changes.items() if k in EDITABLE}
        if changes:
            with self._db() as db:
                db.execute(f"UPDATE tasks SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?", [*changes.values(), task_id])
        return self.task(task_id)
