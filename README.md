# Taskora: meeting transcripts to tracked tasks

![Taskora Banner](assets/banner.png)

Taskora reads a meeting transcript or recording and produces tasks with an owner, a due date, a priority and the exact words that prove each one was agreed.

It began as a Kaggle competition notebook by [B K Harshith Kumar](https://github.com/harshithKumar12) and [Shreyansh Agrawal](https://github.com/shreyansh1756-lgtm). The original is kept in [`taskora.ipynb`](taskora.ipynb). The app in `taskora/` is a later rebuild, written with heavy AI assistance (Claude).

## How it works

```text
transcript, or audio transcribed by Gemini
      |
1. Extractor agent   finds commitments and copies the quote for each
2. Planner agent     decides owner, deadline wording and priority
3. Reviewer agent    re-reads the transcript, merges repeats, fixes mistakes
      |
4. Checks in code    quote is real? owner is in the roster? wording -> date, repeats
      |
SQLite  ->  web page, API, CSV, Notion
```

The three agents are Gemini agents joined in a [Google ADK](https://adk.dev/) `Workflow`. Each answers in a fixed schema and passes its result on through session state.

Step 4 is ordinary code on purpose. Models are unreliable at date arithmetic and can invent names or quotes, so anything that fails a check is marked for a person to review instead of being trusted.

## Run it

Needs Python 3.11+ and a [Gemini API key](https://aistudio.google.com/apikey).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then add GEMINI_API_KEY
python -m taskora
```

Open http://localhost:8000 and paste in `samples/q3_strategy.txt` with the date 25 June 2026. API docs are at `/docs`.

With Docker: `docker build -t taskora . && docker run -p 127.0.0.1:8000:8000 --env-file .env -v taskora:/data taskora`

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/api/meetings` | Process a transcript |
| POST | `/api/meetings/audio` | Transcribe a recording (under 15 MB), then process it |
| GET | `/api/tasks` | List tasks |
| PATCH | `/api/tasks/{id}` | Edit a task or its status |
| POST | `/api/tasks/{id}/notion` | Create the task in Notion |
| GET | `/api/tasks.csv` | Export |
| GET | `/api/health` | Shows whether Gemini and Notion are set up |

For Notion, set `NOTION_TOKEN` and `NOTION_DATA_SOURCE_ID`. The data source needs these properties: `Name` (title), `Owner` and `Source quote` (text), `Priority` and `Status` (select), `Due` (date).

## Tests and evaluation

```bash
pip install -r requirements-dev.txt
pytest                      # no key needed: a scripted model replaces Gemini
python -m eval.run_eval     # scores the live agents on the sample meeting, needs a key
```

The tests cover the workflow, the checks, the API and the Notion request. They don't measure how good Gemini's answers are; the evaluation does that, on one meeting so far. **Live scores have not been recorded yet.**

### What the rebuild fixes

On the sample meeting, the notebook's saved output shows:

- Maya's task ("deliver the asset kits to Alex") was given to Alex, because owners were found by searching for a name.
- The marketing banner task appeared twice.
- Every task was "Medium", including one called a "massive launch blocker".
- Only the extraction step called Gemini. The other agents were defined but never run, and the Notion sync printed a success message without contacting Notion.

## Known limitations

- There is no login, so run it on your own machine or behind your own access control. Transcripts are stored unencrypted in SQLite and sent to Gemini.
- Repeats across meetings are matched by shared words, so very different wording can slip through.
- "Next week" is read as seven days after the meeting.
