# CLAUDE.md: Mountain Software

Working rules for any coding agent (Claude Code, Codex). Codex reads `AGENTS.md`, which
points here.

## Read first, in this order

1. `SPEC.md`: what v1 is and the decisions behind it.
2. `docs/architecture.md`: how the code is laid out and how data flows.
3. `tasks/backlog.md`: the ordered work list. Pick the first task whose status is `todo`
   and whose dependencies are `done`, unless McKinley names a task.
4. The task brief in `tasks/phase-N/`. It holds the goal, files, acceptance criteria and
   verify commands.

Background only: `docs/vision.md` (long term), `docs/roadmap.md` (phases and upgrades),
`docs/decisions.md` (every past decision and why), `docs/spec/prototype-0.md` (route facts).

## What this project is

A public research and resume project. It tests whether weather history, terrain from a DEM,
and dated human observations explain where wind loads snow and where it scours it on
Canadian Rockies peaks, better than a simple aspect-versus-wind rule. v1 adds data
aggregation, user input and plain-language interpretation across a few peaks. It is evidence
synthesis, not a source of safety decisions.

## How to work a task

1. Read the brief. If it lists **Needs McKinley** items that block you, stop and ask one
   short question. Otherwise do not interview; the decisions are made.
2. Set the task status to `doing` in `tasks/backlog.md`.
3. Build it with tests. Keep to the brief's scope; note anything extra in the backlog's
   "Ideas" section instead of building it.
4. Run every verify command in the brief and the full suite (`uv run pytest -q`). Show the
   output.
5. Record any decision you made in `docs/decisions.md` (next free D-number, with the reason).
6. Update `docs/status.md` if an acceptance check changed, and set the task to `done`.
7. Commit with a clear message. One task per commit or PR where practical.
8. **Teach after** (see below), when McKinley asks or at the end of a phase.

## Teach after (McKinley is learning)

The agent builds; McKinley learns from what was built. When McKinley asks, or at the end of
each phase:

1. Explain the task or phase in easy words, with climbing or weather analogies. Define every
   new term once.
2. Walk through the important functions with a small worked example.
3. Explain what each new test proves and what it does not prove.
4. List what could not be checked or was assumed.
5. Quiz with 3 to 5 questions, one at a time. If an answer is wrong, explain and ask again in
   different words.
6. Write a note in `docs/learning-log/` using the template in `docs/learning-log/README.md`.

Do not block the next task on the quiz unless McKinley asks.

## Hard wording rules

- Call the output "relative exposure to potential wind loading", never a hazard rating.
- Never write safe, unsafe, go, or no-go in any output, label, or comment.
- Every output shows evidence, data age, uncertainty, and a link to the official Avalanche Canada forecast.
- Do not use a colour scale that looks like the 5-level avalanche danger scale.
- A model output is never an official warning or a verified observation.

`tests/test_wording.py` fails on banned words in code and docs. Use "idempotent" or "rerun
without duplicates" rather than "safe to rerun".

## Data rules

- The repo is public. Third-party GPX files (Trail Amigo, AllTrails, CalTopo) are never committed and never copied into docs or tests. Keep them in a git-ignored folder.
- The only committed track is McKinley's own North Victoria Strava export (cleared, D46).
- Commit a manifest entry for every track: source, download date, terms note.
- Raw API responses (weather, Avalanche Canada, MIN, stations) stay in git-ignored `data/raw/`.
- For other people's reports and photos, store link, date, author, and extracted facts, never copies.
- Glacier tracks are reference geometry, not travel advice.
- Test fixtures from Avalanche Canada or MIN are small, hand-trimmed, and scrubbed of names and photos.

## Engineering rules

- Python 3.12 with `uv` and `pyproject.toml`. SQLite for the database. `pytest` for tests.
  Use `uv run pytest` and `uv run mountain ...`.
- McKinley runs Windows. Commands in briefs and docs must work in PowerShell
  (`uv run ...` works in both). Use `pathlib`, never hard-coded `/` paths.
- Package layout: `src/mountain_software/<area>/`, tests in `tests/`. Create a folder only
  when a component needs it.
- Schema changes go in a new numbered entry in `db.MIGRATIONS`, one transaction each, with a
  test. Never edit an old migration.
- Store all times in UTC. Store issue time and valid time as separate fields.
- Every derived value records its method version.
- Keep raw API responses. Keep observation date separate from publication date.
- Collectors rerun without duplicate rows (upserts, unique indexes).
- Tests never use the live internet. Use saved sample responses in `tests/fixtures/`.
- Use DEM elevation for terrain work, not GPX elevation.
- New dependencies need a reason in `docs/decisions.md`. Prefer the standard library.
- No multi-agent orchestration, vector database or LLM calls in v1.

## Honesty rules

- Do not say something works until you have run it. Show what you ran.
- Say plainly what you could not verify, and what you assumed.
- Document failed approaches and failed hypotheses in `docs/decisions.md` or `docs/research-log/`.
- Report results as exploratory, with uncertainty.

## Scope guard

Only build what the current task needs. v1 scope is in `SPEC.md` section 5; anything in
`SPEC.md` section 8 is out of scope until McKinley moves it into the backlog.

## Useful commands

```bash
uv sync --group app                 # install, including the app
uv run pytest -q                    # full test suite (no network)
uv run mountain --help              # pipeline CLI
uv run streamlit run app/streamlit_app.py
```
