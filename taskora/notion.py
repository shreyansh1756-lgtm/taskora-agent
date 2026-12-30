"""Creates a real page in a Notion data source for a task."""
import os

import httpx

API = "https://api.notion.com/v1/pages"
VERSION = "2025-09-03"


class NotionError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.getenv("NOTION_TOKEN") and os.getenv("NOTION_DATA_SOURCE_ID"))


def page(task: dict, data_source_id: str) -> dict:
    def text(value):
        return [{"text": {"content": (value or "")[:2000]}}]

    properties = {
        "Name": {"title": text(task["task"])},
        "Owner": {"rich_text": text(task["owner"] or "Unassigned")},
        "Priority": {"select": {"name": task["priority"]}},
        "Status": {"select": {"name": task["status"]}},
        "Source quote": {"rich_text": text(task["quote"])},
    }
    if task["due_date"]:
        properties["Due"] = {"date": {"start": task["due_date"]}}
    return {"parent": {"type": "data_source_id", "data_source_id": data_source_id}, "properties": properties}


async def create(task: dict, transport: httpx.AsyncBaseTransport | None = None) -> str:
    headers = {"Authorization": f"Bearer {os.environ['NOTION_TOKEN']}", "Notion-Version": VERSION}
    async with httpx.AsyncClient(timeout=15, transport=transport) as client:
        try:
            reply = await client.post(API, headers=headers, json=page(task, os.environ["NOTION_DATA_SOURCE_ID"]))
        except httpx.HTTPError as e:
            raise NotionError(f"Couldn't reach Notion ({type(e).__name__})") from e
    if reply.status_code != 200:
        raise NotionError(f"Notion refused the task ({reply.status_code}): {reply.text[:300]}")
    return reply.json()["url"]
