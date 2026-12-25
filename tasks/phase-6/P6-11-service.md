# P6-11: The always-on service

Status: see `tasks/backlog.md` · Size: L · Depends on: P6-10 · Design: `docs/always-on.md`

## Goal

`mountain service run` keeps every built collector fresh on its own, survives crashes, sleep and
restarts, and reports a source that has gone quiet.

## Steps

1. Database: WAL and a 30 s busy timeout in `db.connect`; a `jobs` table (new migration).
2. `service/schedule.py`: what is due, storm rhythm, back-off, one catch-up run. Pure functions, a clock passed in.
3. `service/run.py`: the loop. One queue per website; heavy jobs through `studio_batch`.
4. The least each source should bring, shown on the Data health page and in `mountain status`.
5. Data folder as one setting; move the current data to D: by copy, check, then switch.
6. `mountain service run | status | stop`. One instance at a time. Log file with rotation. Nightly backup.

## Acceptance criteria

- [ ] With a fake clock: 7 days of jobs run at the right hours; 10 h of sleep gives one catch-up run each.
- [ ] A collector that raises, hangs or returns nothing never stops the others.
- [ ] The app reads while a collector writes, without "database is locked".
- [ ] A 24 h run on the desktop with no window and no missed job.
- [ ] `uv run pytest -q` passes.

## Out of scope

Starting with Windows (P6-12). New sources.
