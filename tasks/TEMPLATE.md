# PX-NN: <title>

Status: see `tasks/backlog.md` · Size: S | M | L · Depends on: <ids or none>

## Goal

<One paragraph: what exists when this is done and why it matters for v1.>

## Context (read before starting)

- <existing files, functions, decisions (D-numbers) and docs to reuse>

## Steps

1. <concrete step, naming files and functions>

## Acceptance criteria

- [ ] <observable, testable check>
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_<area>.py
uv run pytest -q
```

## Out of scope

- <what not to build here>

## Needs McKinley

None.

## Teach after

- <concepts to explain afterwards>
