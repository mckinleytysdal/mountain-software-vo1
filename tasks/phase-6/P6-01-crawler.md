# P6-01: Crawler framework and the first web source

Status: see `tasks/backlog.md` · Size: M · Depends on: P5-05

## Goal

A polite, logged way to read public mountain reports from websites whose terms allow it, with
the first source (the ACMG Mountain Conditions Report) collecting live, and a crawl interval
that shortens when a storm is forecast over the peaks (D76, D78).

## Context (read before starting)

- D76: no logged-in Facebook or Instagram agents; no scraping of sites whose terms forbid it.
- P3-02 phrase rules (`labels/rules.py`) give the first facts; the local model comes in P6-03.
- Data rules in `CLAUDE.md`: for other people's reports store link, date, author and extracted
  facts, never copies; raw responses stay in git-ignored `data/raw/`.

## Steps

1. Source registry `data/sources/web_sources.toml`: one entry per site with what its terms and
   robots.txt say, the date they were read, whether it may be crawled, and whether its text may
   go to a language model. The crawler refuses anything not allowed.
2. Polite fetcher: robots.txt obeyed (unreadable robots.txt refuses the host), at most one
   request per 5 s per host or the site's Crawl-delay if longer, a User-Agent naming the project.
3. Schema: `web_fetches` (every request), `web_reports` (link and metadata), `web_facts`
   (rule, label, quote of at most 200 characters, peak and how it was matched).
4. Mountain Conditions Report adapter: newest reports from the list page; `--history N` reads
   older report ids a few at a time.
5. Storm-aware interval: daily, every 6 h when the newest HRDPS run shows 10 cm of snow in 24 h
   in one cell or a 60 km/h 700 hPa wind; `mountain web crawl --if-due` for an hourly scheduler.

## Acceptance criteria

- [ ] `mountain web sources` lists every site with its terms note; meteoblue, Mountain-Forecast,
      SummitPost and Bob Spirko are not crawled, and the reason is shown.
- [ ] Tests (offline, fake transport) prove: robots.txt read once and obeyed, Crawl-delay kept,
      refusal on an unreadable robots.txt, no report text stored, rerun without duplicates.
- [ ] A live crawl stores MCR reports with links, dates, guides, points and wind facts.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_web.py
uv run mountain web sources
uv run mountain web crawl --source web_mcr --history 40
uv run mountain web facts
uv run pytest -q
```

## Not in scope

The local model (P6-03), search (P6-04), adapters for other sites (P6-02), showing web facts
in the app, and turning the hourly scheduler on (McKinley's call).
