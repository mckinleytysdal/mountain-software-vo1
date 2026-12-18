# P3-04: Trip-report link register

Status: see `tasks/backlog.md` · Size: S · Depends on: P3-01

## Goal

Record other people's trip reports as links with date, author and hand-extracted facts, so they can be used as evidence without copying their content.

## Context (read before starting)

- Data rule: link, date, author, extracted facts only. Observation schema supports `source_type = "other_report"` and evidence rows.

## Steps

1. Add a small form in the Input page: URL, author, report date, peak, and one or more extracted facts mapped to observation fields (with `confidence = "low"` default).
2. Store as observations with an evidence row holding the URL and an optional quote under 200 characters.

## Acceptance criteria

- [x] A report without a URL is refused.
- [x] Quotes over 200 characters are refused.
- [x] Stored rows show in `mountain status` counts.
- [x] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [x] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_report_links.py
uv run pytest -q
```

## Out of scope

- Scraping any site.
- Automatic extraction (upgrade v2).

## Needs McKinley

None.

## Teach after

- Copyright basics: link and summarise, do not copy.
