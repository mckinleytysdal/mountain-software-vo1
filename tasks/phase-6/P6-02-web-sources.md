# P6-02: Open-web report sources (Explor8ion first)

Status: see `tasks/backlog.md` · Size: M · Depends on: P6-01

## Goal

More public trip reports in the network, from sites whose terms and robots.txt allow it. The
first is Explor8ion (Vern Dewit's ~930 trip reports across the Rockies), used the way its
robots.txt allows: search and reference, never AI training or a language model (D78, D80).

## Context (read before starting)

- D76 and D78: which sites are read and how; the polite fetcher; facts and links, never copies.
- `data/sources/web_sources.toml`: the registry. A site is crawled only when its entry allows it.
- A trip report's date is the day of the climb. CLAUDE.md: keep observation date apart from
  publication date.

## Steps

1. Shared adapter code (`web/store.py`): the logged fetch and the report writer, used by MCR too.
2. Migration 17: the `web_explor8ion` data source and `web_reports.observed_date`.
3. Explor8ion adapter: the `/trips/` list (one page, every trip with its date and place), then
   trip pages: title, trip date, place, activity, the GPS-link map centre, rule facts with
   quotes. A regular crawl reads trips from the last 60 days; `--history N` reads older ones.
4. Recheck the parked sites' terms; record what was found.

## Acceptance criteria

- [ ] `mountain web sources` shows Explor8ion allowed with adapter `explor8ion`, AI extraction off.
- [ ] Offline tests: list dates from year sections, trip metadata and map point, no text stored,
      `/search/` never fetched, rerun without duplicates, layout change reported.
- [ ] A live crawl stores Explor8ion trips with links, dates and facts.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_web.py tests/test_web_explor8ion.py
uv run mountain web sources
uv run mountain web crawl --source web_explor8ion --history 1000
uv run mountain web facts --limit 20
uv run pytest -q
```

## Not in scope

Sending any Explor8ion text to a language model (its robots.txt says ai-train=no; P6-03 must
skip it), showing web reports in the app (later), and sites whose terms are still unread.
