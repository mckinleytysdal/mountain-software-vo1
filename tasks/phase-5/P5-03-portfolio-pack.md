# P5-03: Portfolio pack and v1 release

Status: see `tasks/backlog.md` · Size: S · Depends on: P5-01, P5-02, P4-03

## Goal

Make the project presentable: README, screenshots, refreshed overview PDF, v1 tag.

## Context (read before starting)

- `scripts/make_overview_pdf.py`, `docs/mountain-software-overview.pdf`, `README.md`.

## Steps

1. Rewrite README: what it is, what it is not, screenshots, how to run, results so far (with uncertainty), data licences.
2. Regenerate the overview PDF.
3. Update `docs/status.md` with the v1 done checks from SPEC.md section 6.
4. Propose the `v1.0.0` tag to McKinley (do not push tags without his yes).

## Acceptance criteria

- [ ] Every SPEC.md section 6 check is marked passed or explicitly not, with how it was checked.
- [ ] README links all resolve (test).
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q
uv run python scripts/make_overview_pdf.py
```

## Out of scope

- Website (upgrade v4).

## Needs McKinley

None.

## Teach after

- How to talk about exploratory results honestly in a portfolio.
