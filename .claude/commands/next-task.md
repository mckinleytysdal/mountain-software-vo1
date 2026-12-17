---
description: Pick the next task from tasks/backlog.md and build it end to end
---

Follow `CLAUDE.md` exactly.

1. Read `SPEC.md`, `docs/architecture.md` and `tasks/backlog.md`.
2. Task to work: $ARGUMENTS. If empty, pick the first `todo` task whose dependencies are all `done`.
3. Read its brief in `tasks/phase-N/` and every file listed under Context.
4. If a **Needs McKinley** item blocks the task, ask one short question and stop.
   Otherwise set the task to `doing` in `tasks/backlog.md` and build it with tests.
5. Run every Verify command and `uv run pytest -q`. Show the output.
6. Tick the acceptance boxes, record decisions in `docs/decisions.md`, update
   `docs/architecture.md` and `docs/status.md` if needed, set the task to `done`.
7. Commit on a feature branch. Summarise what was built, what was verified and what was not.
   Do not start teaching unless asked; offer `/teach`.
