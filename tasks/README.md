# Tasks

How work is organised for coding agents (Claude Code, Codex).

- [`backlog.md`](backlog.md): the ordered list with status. Start here.
- `phase-N/`: one brief per task. Each brief has Goal, Context, Steps, Acceptance criteria,
  Verify commands, Out of scope, Needs McKinley, and Teach after.
- [`TEMPLATE.md`](TEMPLATE.md): copy it for a new task.

## Workflow

1. Pick the first `todo` task in `backlog.md` whose dependencies are `done` (or the one
   McKinley names). Set it to `doing`.
2. Read the brief and the files it lists under Context.
3. Build with tests. Stay in scope; add extra ideas to the backlog's Ideas section.
4. Run the brief's Verify commands and `uv run pytest -q`. Paste the results in the PR or
   commit message.
5. Tick the acceptance boxes in the brief, record decisions in `docs/decisions.md`, set the
   task to `done`.
6. At the end of a phase (or when McKinley asks), teach after: `docs/learning-log/README.md`.

In Claude Code, `/next-task` and `/teach` (in `.claude/commands/`) run steps 1 to 5 and 6.

## Sizes

S about half a day, M about a day, L two or more days of agent work. Split an L task into
smaller commits.
