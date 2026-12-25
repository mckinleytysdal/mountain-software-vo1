# P6-13: Score and rebuild when new weather arrives

Status: see `tasks/backlog.md` · Size: M · Depends on: P6-11

## Goal

After each new HRDPS run, score every peak and rebuild the website, so the page is never more than
a few hours old while the PC is on.

## Acceptance criteria

- [ ] The rebuild swaps in whole: a reader never sees half a site.
- [ ] All 52 peaks in under a minute with worker processes, at low priority.
- [ ] The start page shows each source's age and any quiet source.
- [ ] `uv run pytest -q` passes.
