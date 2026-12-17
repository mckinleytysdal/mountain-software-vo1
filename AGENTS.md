# AGENTS.md

Instructions for Codex and any other coding agent.

The rules for this repository live in [`CLAUDE.md`](CLAUDE.md). They apply to every agent,
not only Claude Code. Read it fully before you change anything. In short:

1. Read `SPEC.md`, `docs/architecture.md`, then `tasks/backlog.md`.
2. Work one task brief from `tasks/phase-N/` at a time. Stay inside its scope.
3. Run the brief's verify commands and `uv run pytest -q`. Show the output.
4. Record decisions in `docs/decisions.md`; update the task status in `tasks/backlog.md`.
5. Teach McKinley after building, when he asks or at the end of a phase
   (`docs/learning-log/README.md`).

Hard rules: never write safe, unsafe, go or no-go in code, docs or outputs; never commit
third-party GPX files or raw API data; tests never use the network; all times in UTC.
