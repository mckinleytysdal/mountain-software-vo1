# P3-03: Add a route from the app

Status: see `tasks/backlog.md` · Size: S · Depends on: P1-02

## Goal

Upload a GPX file in the app and have it stored, recorded in the manifest and loaded, without hand-editing files.

## Context (read before starting)

- `routes.py` loads from the manifest; D6, D9, D10 describe source rows and folders.
- Third-party tracks must stay git-ignored.

## Steps

1. App form: file, route name, peak, region, source (own / third-party), source URL, terms note.
2. Save to `data/routes/own/` or `data/routes/third_party/`; append a `[[routes]]` block to the manifest with `committed_to_repo = false`.
3. Run the existing route load for that route and show distance, gain and point count.

## Acceptance criteria

- [ ] Uploaded third-party files land in the ignored folder (hygiene test still passes).
- [ ] The manifest entry parses and loads (test with a synthetic GPX from `tests/gpx_factory.py`).
- [ ] Duplicate upload of the same file (same SHA-256) is refused.
- [ ] `uv run pytest -q` passes; `tests/test_wording.py` passes.
- [ ] Decisions recorded in `docs/decisions.md`; `docs/architecture.md` updated if a table, package or command was added.

## Verify

```bash
uv run pytest -q tests/test_route_upload.py tests/test_repo_hygiene.py
uv run pytest -q
```

## Out of scope

- Editing or deleting routes from the app.

## Needs McKinley

None.

## Teach after

- File hashes as fingerprints.
