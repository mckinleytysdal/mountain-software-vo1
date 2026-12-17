# P2-02: MIN report ingestion

Status: see `tasks/backlog.md` · Size: L · Depends on: P2-01

## Goal

Store public Mountain Information Network reports for the three regions, with location, observation time and link, as raw material for wind-loading labels.

## Context (read before starting)

- Endpoint `api.avalanche.ca/min/en/submissions`, date range at most 31 days per request (`docs/avalanche-canada-api.md`).
- Planned schema from the Dec 16 milestone plan: `min_submissions` then `label_candidates` (P3-02).
- Data rule: store link, date, author handle, extracted facts; never copy photos; keep raw JSON only in `data/raw/min/`.

## Steps

1. `avcan/min.py`: fetch in 31-day windows over a date range, keep submissions within each region's bounding box plus 10 km.
2. Migration: `min_submissions` (submission_id unique, observed_utc, published_utc, lat, lon, region_id, title, url, obs_types, wind-related fields as JSON text, raw_path, fetched_utc).
3. CLI: `mountain avcan min --since YYYY-MM-DD [--until ...]`.
4. Extend `scripts/capture_avcan_fixtures.py` to save 5 to 10 trimmed MIN submissions (names and photo URLs removed).
5. Record the real field names in `docs/avalanche-canada-api.md`.

## Acceptance criteria

- [ ] A 90-day range makes 3 requests (31-day windows), tested with a fake fetch.
- [ ] Submissions outside the regions are dropped; inside ones keep region_id.
- [ ] Rerun adds no duplicates; observed and published times are separate.
- [ ] No personal data in committed fixtures (hygiene test checks for photo URLs).
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_min.py tests/test_repo_hygiene.py
uv run mountain avcan min --since 2026-11-01   # on McKinley's PC
uv run pytest -q
```

## Out of scope

- Turning reports into labels (P3-02).

## Needs McKinley

- Same fixture capture run as P2-01.

## Teach after

- Pagination by date window.
- Why observation time and publication time differ.
