# P4-02: Plain-language conditions brief (template-based)

Status: see `tasks/backlog.md` · Size: M · Depends on: P4-01

## Goal

Turn a conditions summary into a short, readable paragraph per peak where every sentence links to its evidence, with data age, uncertainty and the official forecast link. No LLM: templates and rules only.

## Context (read before starting)

- Wording rules in `CLAUDE.md`; `tests/test_wording.py`.

## Steps

1. Create `conditions/brief.py` with `render_brief(summary) -> Brief` (markdown text plus a list of evidence items, each with source, time and value).
2. Sentence templates chosen by simple thresholds, for example: recent snow ('About 18 cm of snow fell in the last 72 h (HRDPS run 2026-11-09 12Z, 6 h old).'), wind transport, warming, data gaps.
3. Always end with: the official Avalanche Canada forecast link and issue time, and the line that this is relative exposure to potential wind loading, not a hazard rating.
4. Method version `brief-v1`. Thresholds in one dataclass, recorded with the output.

## Acceptance criteria

- [ ] Every sentence has at least one evidence item (test).
- [ ] The banned-word list never appears in any template (test renders every template branch and checks).
- [ ] Missing official forecast gives an explicit 'no official forecast found' line with the general link.
- [ ] Snapshot tests for 3 fixture situations: calm, storm with wind, missing data.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_conditions_brief.py tests/test_wording.py
uv run mountain conditions brief --peak victoria_north --as-of 2026-11-09T18:00Z
uv run pytest -q
```

## Out of scope

- LLM-written text (upgrade v5 agent).

## Needs McKinley

None.

## Teach after

- Templates vs generated text: why templates are easier to trust and test.
