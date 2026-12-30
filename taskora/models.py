"""Data passed between the agents, and returned by the API."""
from datetime import date
from enum import Enum

from pydantic import BaseModel, Field


class Priority(str, Enum):
    high = "High"
    medium = "Medium"
    low = "Low"


class Status(str, Enum):
    pending = "Pending"
    in_progress = "In progress"
    done = "Done"


class Commitment(BaseModel):
    task: str = Field(description="What has to be done, as a short instruction starting with a verb")
    quote: str = Field(description="The exact words from the transcript that show this was agreed, copied verbatim")


class Commitments(BaseModel):
    items: list[Commitment]


class PlannedTask(Commitment):
    owner: str | None = Field(description="Who does the work, exactly as written in the roster, or null if nobody took it")
    deadline_phrase: str | None = Field(description="Deadline in the speaker's own words, e.g. 'by next week', or null")
    priority: Priority
    priority_reason: str = Field(description="One short sentence explaining the priority")


class Plan(BaseModel):
    tasks: list[PlannedTask]


class Task(PlannedTask):
    """A checked task, ready to store."""
    due_date: date | None = None
    needs_review: list[str] = Field(default_factory=list, description="Why a person should check this task")


class PipelineResult(BaseModel):
    speakers: list[str]
    tasks: list[Task]
    extracted: int
    already_tracked: list[str] = Field(default_factory=list)
