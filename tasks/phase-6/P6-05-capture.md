# P6-05: Manual capture

Status: see `tasks/backlog.md` · Size: S · Depends on: P6-04

## Goal

A quick way to keep what McKinley reads in posts the crawler may not read (Facebook groups,
Instagram, forums, email): paste the text with its link and dates; the phrase rules find the
wind facts; the text stays private on this PC (D76, D83).

## Context (read before starting)

- D76: no agents that log into Facebook or Instagram; capture by hand instead.
- CLAUDE.md data rules: for other people's reports keep link, date, author and extracted facts,
  never copies in the database or the repository.

## Steps

1. Migration 19: the `manual_capture` source, `captures` (link, platform, author as shown,
   posted and trip dates, optional peak, note, path of the raw text) and `capture_facts`.
2. `capture.py`: the text goes to git-ignored `data/raw/captures/`; facts by the P3-02 rules with
   200-character quotes; the picked peak wins unless the quote names one; the same text twice
   is one capture; refusals with a reason; `reextract` after a rule change.
3. `mountain capture add/list/reextract`; Input page tab "Capture a post".
4. Search includes captures by platform, author, note and quotes, never the pasted text.

## Acceptance criteria

- [ ] Offline tests: text kept out of the database, facts and peaks, rerun without duplicates,
      refusals, search finds a quote but not the pasted text, CLI, Input page tab.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_capture.py tests/test_app.py
uv run mountain capture add --file post.txt --platform facebook --url https://... --trip-date 2026-12-18
uv run mountain capture list
uv run pytest -q
```

## Not in scope

Screenshots (need a local vision model: P6-03), a one-click browser capture (needs a small local
endpoint or browser extension; decide later), and reading captures with the local model (P6-03).
