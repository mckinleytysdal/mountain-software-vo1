# P6-04: Search

Status: see `tasks/backlog.md` · Size: S · Depends on: P6-02

## Goal

One search box over everything the database holds about the mountains: peaks, web reports,
Mountain Information Network reports and field observations, by title, place, author and the
quotes behind each fact (D76, D81).

## Context (read before starting)

- D78, D80: report text is never stored, so only titles, metadata and quotes can be searched.
- D76 named SQLite FTS5 plus sqlite-vec embeddings from a local model.

## Steps

1. Migration 18: an FTS5 table `search_index` (Porter stemming, accents ignored) and
   `search_meta` for the index signature.
2. `search.py`: build the index from the source tables; rebuild when a signature of their
   counts and newest times changes; plain-word queries (all words, `word*` prefix), never FTS
   operators; filters by kind, peak and date; BM25 rank with titles weighted 3 to 1.
3. `mountain search WORDS [--kind] [--peak] [--since] [--limit] [--rebuild]`.
4. App page Search.

## Acceptance criteria

- [ ] Offline tests: index builds and rebuilds only on change; stemming; title rank; filters;
      a query with FTS syntax never errors; migration 18; CLI; app page.
- [ ] Live: `mountain search wind slab` returns MIN and web reports with quotes and links.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_search.py tests/test_app.py
uv run mountain search wind slab --limit 5
uv run mountain search cornice* --kind web_report
uv run pytest -q
```

## Not in scope

Embeddings and search by meaning (D81: deferred until full text of model-allowed sources is
read in P6-03 and an embedding model is chosen), searching report text (never stored).
