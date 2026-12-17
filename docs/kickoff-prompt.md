# Kickoff: starting v1 in Claude Code or Codex

## 1. On the Windows PC (PowerShell)

```powershell
cd <your clone of mountain-software-vo1>
git fetch origin
git checkout claude/build-ready-structure   # or main, once PR #1 and this PR are merged
uv sync --group app
uv run pytest -q                             # expect about 139 passed, 3 skipped
```

## 2. Start the agent in the repo folder

- Claude Code: run `claude`, then type `/next-task` (or `/next-task P1-01`).
- Codex: start it in the repo folder and paste the prompt below. It reads `AGENTS.md`.

## 3. Prompt to paste (either agent)

---

Read `CLAUDE.md` (Codex: `AGENTS.md`, then `CLAUDE.md`), `SPEC.md`, `docs/architecture.md`
and `tasks/backlog.md`. Work the first `todo` task whose dependencies are `done`. Follow its
brief exactly: build with tests, run every Verify command and `uv run pytest -q`, show the
output, record decisions, and update the backlog status. Work on a feature branch and commit
when the acceptance criteria pass. Then continue with the next task in the same phase. Stop
at the end of the phase, or when a **Needs McKinley** item blocks you, and tell me. Do not
teach until I ask; when I do, follow the teach-after steps in `CLAUDE.md`.

---

## 4. After each phase

Ask for `/teach phase-N` (Claude Code) or "teach me phase N" (Codex). The agent explains,
quizzes and writes a note in `docs/learning-log/`.
