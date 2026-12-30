"""Runs the agents, then checks their work in code before anything is stored."""
import os
from datetime import date

from google import genai
from google.adk.models import BaseLlm
from google.adk.runners import InMemoryRunner
from google.genai import types

from . import dates, text
from .agents import DEFAULT_MODEL, build_workflow, default_model
from .models import PipelineResult, Plan, Task

APP = "taskora"


class PipelineError(RuntimeError):
    """The agents didn't produce a usable answer."""


async def run_agents(transcript: str, roster: list[str], model: BaseLlm) -> dict:
    runner = InMemoryRunner(node=build_workflow(model), app_name=APP)
    session = await runner.session_service.create_session(
        app_name=APP, user_id=APP, state={"transcript": transcript, "roster": roster}
    )
    message = types.Content(role="user", parts=[types.Part(text=transcript)])
    try:
        async for event in runner.run_async(user_id=APP, session_id=session.id, new_message=message):
            if event.error_code or event.error_message:
                raise PipelineError(f"{event.author}: {event.error_message or event.error_code}")
    except PipelineError:
        raise
    except Exception as e:
        raise PipelineError(f"{type(e).__name__}: {e}") from e
    state = (await runner.session_service.get_session(app_name=APP, user_id=APP, session_id=session.id)).state
    if "reviewed" not in state:
        raise PipelineError("the agents finished without a plan")
    return state


def check(plan: Plan, transcript: str, roster: list[str], meeting_date: date) -> list[Task]:
    """Rules the model can't talk its way past: real quotes, real people, real dates, no repeats."""
    names = {n.lower(): n for n in roster}
    checked: list[Task] = []
    for item in plan.tasks:
        task = Task(**item.model_dump())
        if not text.quote_in(task.quote, transcript):
            task.needs_review.append("The quote isn't in the transcript")
        if task.owner:
            known = names.get(task.owner.strip().lower())
            if not known:
                task.needs_review.append(f"{task.owner} isn't in the roster")
            task.owner = known
        if not task.owner:
            task.needs_review.append("No owner")
        task.due_date = dates.resolve(task.deadline_phrase, meeting_date)
        if task.deadline_phrase and not task.due_date:
            task.needs_review.append(f"Couldn't turn \"{task.deadline_phrase}\" into a date")
        if not any(task.owner == t.owner and text.same_task(task.task, t.task) for t in checked):
            checked.append(task)
    return checked


async def process(
    transcript: str,
    meeting_date: date,
    roster: list[str] | None = None,
    open_tasks: list[tuple[str, str | None]] = (),
    model: BaseLlm | None = None,
) -> PipelineResult:
    found = text.speakers(transcript)
    roster = roster or found
    state = await run_agents(transcript, roster, model or default_model())
    tasks = check(Plan.model_validate(state["reviewed"]), transcript, roster, meeting_date)

    new, tracked = [], []
    for t in tasks:
        repeat = any(owner == t.owner and text.same_task(t.task, title) for title, owner in open_tasks)
        tracked.append(t.task) if repeat else new.append(t)
    return PipelineResult(
        speakers=found, tasks=new, extracted=len(state["commitments"]["items"]), already_tracked=tracked
    )


async def transcribe(audio: bytes, mime_type: str) -> str:
    """Speech to text with speaker labels, using Gemini."""
    try:
        reply = await genai.Client().aio.models.generate_content(
            model=os.getenv("TASKORA_MODEL", DEFAULT_MODEL),
            contents=[
                types.Part.from_bytes(data=audio, mime_type=mime_type),
                "Transcribe this meeting word for word. Start each turn on a new line as 'Name: words'. "
                "Use a person's name if it is spoken, otherwise 'Speaker 1', 'Speaker 2'. Output only the transcript.",
            ],
        )
    except Exception as e:
        raise PipelineError(f"transcription failed: {type(e).__name__}: {e}") from e
    if not (reply.text or "").strip():
        raise PipelineError("no speech was found in the audio")
    return reply.text.strip()
