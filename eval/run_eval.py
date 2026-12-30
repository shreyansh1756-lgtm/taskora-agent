"""Scores the live agents on the sample meeting. Needs GEMINI_API_KEY.   python -m eval.run_eval

"any" in expected.json marks points where the transcript itself is unclear, so they aren't scored.
"""
import asyncio
import json
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from taskora.pipeline import process

ROOT = Path(__file__).resolve().parent.parent


def score(tasks: list[dict], expected: list[dict]) -> dict:
    left, rows = list(tasks), []
    for e in expected:
        hits = [t for t in left if any(m in t["task"].lower() for m in e["match"])]
        for t in hits:
            left.remove(t)
        first = hits[0] if hits else {}
        rows.append({
            "expected": e["match"][0], "found": bool(hits), "duplicates": max(0, len(hits) - 1),
            **{k: None if e[k] == "any" else bool(hits) and first[f] == e[k]
               for k, f in (("owner", "owner"), ("due", "due_date"), ("priority", "priority"))},
        })
    total = lambda k: f"{sum(r[k] is True for r in rows)}/{sum(r[k] is not None for r in rows)}"
    return {"found": total("found"), "owner": total("owner"), "due": total("due"), "priority": total("priority"),
            "duplicates": sum(r["duplicates"] for r in rows), "unexpected": [t["task"] for t in left], "rows": rows}


async def main():
    load_dotenv()
    e = json.loads((ROOT / "eval/expected.json").read_text())
    result = await process((ROOT / e["transcript"]).read_text(), date.fromisoformat(e["meeting_date"]), e["roster"])
    report = score([t.model_dump(mode="json") for t in result.tasks], e["tasks"])
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
