"""Commands for what people report: official forecasts, MIN, websites, pasted posts, labels and search."""

from __future__ import annotations

import argparse
from datetime import UTC, date, datetime
from pathlib import Path

from .. import db


def cmd_avcan_forecasts(args: argparse.Namespace) -> int:
    from ..avcan import forecasts as fc
    from ..avcan.client import http_fetch

    conn = db.connect(args.db)
    report = fc.collect(conn, http_fetch, Path(args.raw_dir))
    print(f"== Avalanche Canada forecasts: {report.areas} areas, {report.forecasts} forecasts stored")
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    mapped = {r["peak_id"]: r for r in conn.execute("SELECT * FROM peak_forecast_areas")}
    for r in fc.current_for_peaks(conn, now):
        m = mapped[r["peak_id"]]
        print(f"   {r['peak_id']:18s} {r['area_title']}")
        print(f"   {'':18s} summit grid {m['points_inside']}/{m['points_total']} points inside"
              f"{'' if m['summit_inside'] else ' (summit point itself is outside this area)'}")
        if r["date_issued_utc"]:
            print(f"   {'':18s} issued {r['date_issued_utc']}, valid until {r['valid_until_utc']}"
                  f"{'' if r['still_valid'] else ' (expired)'} by {r['owner']}")
            print(f"   {'':18s} {r['url']}")
    for note in report.notes:
        print(f"   note: {note}")
    print("   These are Avalanche Canada's forecasts: read them there. Forecast text and ratings are not copied.")
    return 0


def cmd_avcan_min(args: argparse.Namespace) -> int:
    from ..avcan import min as mn
    from ..avcan.client import http_fetch

    conn = db.connect(args.db)
    since = date.fromisoformat(args.since)
    until = date.fromisoformat(args.until) if args.until else datetime.now(UTC).date()
    report = mn.collect(conn, http_fetch, since, until, Path(args.raw_dir), refresh=args.refresh)
    print(f"== MIN reports {since}..{until}: {report.windows} windows, {report.requests} requests")
    print(f"   {report.seen} reports seen, {report.kept} inside our regions, {report.unchanged} unchanged, "
          f"{report.rows_written} rows written")
    for region_id, n, newest in conn.execute(
        "SELECT region_id, COUNT(*), MAX(observed_utc) FROM min_submissions GROUP BY region_id ORDER BY region_id"
    ):
        print(f"   {region_id:12s} {n:5d} stored, newest observed {newest}")
    for note in report.notes:
        print(f"   note: {note}")
    for err in report.errors:
        print(f"   error: {err}")
    return 1 if report.errors else 0


def cmd_obs_load(args: argparse.Namespace) -> int:
    from ..observations.schema import load_file
    from ..observations.store import store_observations

    conn = db.connect(args.db)
    total = 0
    for f in args.files:
        obs = load_file(Path(f))
        total += store_observations(conn, obs)
        print(f"{f}: {len(obs)} observations")
    n = conn.execute("SELECT COUNT(*), SUM(needs_review) FROM observations").fetchone()
    print(f"database now holds {n[0]} observations ({n[1] or 0} still need review)")
    return 0


def cmd_labels_propose(args: argparse.Namespace) -> int:
    from ..labels import candidates as lc
    from ..labels.rules import RULES

    conn = db.connect(args.db)
    r = lc.propose(conn)
    print(f"== label candidates from {r.reports} MIN reports ({r.without_text} without a raw text file)")
    print(f"   {r.new} new, {r.refreshed} refreshed (still to review), {r.kept_reviewed} already reviewed and kept")
    for rule_id, n in sorted(r.by_rule.items()):
        print(f"   {rule_id:24s} {n:4d}  proposes {RULES[rule_id].label:9s} {RULES[rule_id].description}")
    print("   Every candidate needs a person's review (app page 'Review labels'); none is accepted automatically.")
    return 0


def cmd_labels_stats(args: argparse.Namespace) -> int:
    from ..labels import candidates as lc

    s = lc.stats(db.connect(args.db))
    print("== label candidates")
    print("   by status:  " + ", ".join(f"{k} {v}" for k, v in s["by_status"].items()))
    print("   by match:   " + (", ".join(f"{k} {v}" for k, v in sorted(s["by_match"].items())) or "none"))
    print(f"   reports with a candidate: {s['reports_with_candidates']}")
    print("   by status and label:")
    for status, label, n in s["by_label"]:
        print(f"     {status:9s} {label:10s} {n:4d}")
    print(f"   reviewed MIN labels promoted to observations: {s['promoted_observations']} "
          "(the B0 vs M1 scoring needs at least 10 reviewed labels)")
    return 0


def cmd_labels_promote(args: argparse.Namespace) -> int:
    from ..labels.promote import promote

    r = promote(db.connect(args.db))
    print(f"== {r.promoted} observations from accepted candidates, {r.removed} removed (no accepted label left)")
    for sid in r.conflicts:
        print(f"   conflict, not promoted: {sid} has none_seen and a wind label accepted")
    return 0


def cmd_web_sources(args: argparse.Namespace) -> int:
    from ..web.registry import load_sources

    for src in load_sources(Path(args.registry)).values():
        state = "allowed" if src.allowed else "not crawled"
        built = f"adapter {src.adapter}" if src.adapter else "no adapter"
        print(f"{src.source_id:24} {state:12} {built:14} terms checked {src.terms_checked or '-'}")
        print(f"    {src.terms_summary}")
    return 0


def cmd_web_crawl(args: argparse.Namespace) -> int:
    from ..health.sources import logged_run
    from ..web import cadence, explor8ion, mcr
    from ..web.polite import PoliteFetcher
    from ..web.registry import NotAllowed, load_sources, require_allowed
    from ..web.store import CrawlReport

    sources = load_sources(Path(args.registry))
    if args.source not in sources:
        print(f"unknown source {args.source}; see mountain web sources")
        return 2
    try:
        src = require_allowed(sources[args.source])
    except NotAllowed as exc:
        print(f"not crawled: {exc}")
        return 2
    conn = db.connect(args.db)
    now = datetime.now(UTC)
    if args.if_due:
        is_due, why = cadence.due(conn, src.source_id, now)
        print(f"{src.source_id}: {'due' if is_due else 'not due'} ({why})")
        if not is_due:
            return 0
    adapters = {"mcr": mcr, "explor8ion": explor8ion}
    fetcher = PoliteFetcher(delay_s=src.delay_s)
    with logged_run(conn, src.source_id, "web crawl") as run:
        report = run.track(CrawlReport())
        adapters[src.adapter].crawl(conn, fetcher, Path(args.raw_dir), now=now, history=args.history, report=report)
    for line in report.notes + report.errors:
        print(line)
    return 0 if not report.errors else 1


def cmd_web_reparse(args: argparse.Namespace) -> int:
    from ..web import explor8ion, mcr
    from ..web.registry import load_sources

    adapters = {"mcr": mcr, "explor8ion": explor8ion}
    sources = load_sources(Path(args.registry))
    ids = [s for s in sources if sources[s].adapter in adapters] if args.source == "all" else [args.source]
    conn = db.connect(args.db)
    bad = 0
    for sid in ids:
        if sid not in sources or sources[sid].adapter not in adapters:
            print(f"{sid}: no adapter to re-read; see mountain web sources")
            return 2
        rep = adapters[sources[sid].adapter].reparse(conn, Path(args.raw_dir))
        for line in rep.notes + rep.errors:
            print(line)
        bad += len(rep.errors)
    return 0 if not bad else 1


def cmd_web_facts(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    rows = conn.execute(
        """SELECT COALESCE(r.observed_date, r.published_date) AS d, r.title, r.url, f.label, f.peak_id, f.peak_how, f.quote
           FROM web_facts f JOIN web_reports r USING (url)
           ORDER BY d DESC, r.url, f.rule_id LIMIT ?""", (args.limit,)).fetchall()
    for d, title, url, label, peak, how, quote in rows:
        print(f"{d}  {label:9} {peak or '-':22} ({how or 'no peak'})  {title}\n    \"{quote}\"\n    {url}")
    print(f"{len(rows)} facts shown")
    return 0


def cmd_capture_add(args: argparse.Namespace) -> int:
    from .. import capture as cp

    if bool(args.text) == bool(args.file):
        print("give the post as --text or --file (one of them)")
        return 2
    text = args.text or Path(args.file).read_text(encoding="utf-8")
    conn = db.connect(args.db)
    try:
        saved = cp.add(conn, text, url=args.url, platform=args.platform, author=args.author, posted=args.posted,
                       observed=args.trip_date, peak_id=args.peak, note=args.note, raw_dir=Path(args.raw_dir))
    except cp.CaptureError as exc:
        print(f"not saved: {exc}")
        return 2
    print(f"capture {saved.capture_id} {'saved' if saved.new else 'updated (same text as before)'}; "
          f"text kept privately in {saved.raw_path}")
    for f in saved.facts:
        print(f"  {f.label:9} {f.peak_id or '-':20} ({f.peak_how or 'no peak'})  \"{f.quote}\"")
    if not saved.facts:
        print("  no wind facts found by the phrase rules")
    return 0


def cmd_capture_import(args: argparse.Namespace) -> int:
    from .. import capture as cp

    inbox = Path(args.inbox) if args.inbox else cp.INBOX
    rep = cp.import_inbox(db.connect(args.db), inbox, Path(args.raw_dir))
    for e in rep.errors:
        print(f"rejected {e}")
    print(f"{rep.new} new posts from the browser button, {rep.facts} facts, {rep.known} already stored, {len(rep.errors)} rejected")
    return 0


def cmd_capture_list(args: argparse.Namespace) -> int:
    from .. import capture as cp

    conn = db.connect(args.db)
    rows = cp.recent(conn, args.limit)
    for c in rows:
        when = c["observed_date"] or c["posted_date"] or c["captured_utc"][:10]
        print(f"{c['capture_id']:4}  {when}  {c['platform']:9} {c['author'] or '-':20} {c['url'] or ''}")
        for f in c["facts"]:
            print(f"        {f['label']:9} {f['peak_id'] or '-':20} \"{f['quote']}\"")
    print(f"{len(rows)} captures shown")
    return 0


def cmd_capture_reextract(args: argparse.Namespace) -> int:
    from .. import capture as cp

    n, f = cp.reextract(db.connect(args.db))
    print(f"{n} captures re-read, {f} facts")
    return 0


def cmd_extract_llm(args: argparse.Namespace) -> int:
    from ..extract import llm

    conn = db.connect(args.db)
    try:
        model = llm.LocalModel(model=args.model, base_url=args.base_url)
    except llm.NotLocal as exc:
        print(f"refused: {exc}")
        return 2
    kinds = ("web_report", "capture", "min") if args.kind == "all" else (args.kind,)

    def checked_inputs():
        items = llm.texts(conn, Path(args.raw_dir), kinds)
        check = getattr(args, "batch_check", lambda: None)
        while True:
            check()
            item = next(items, None)
            if item is None:
                return
            yield item

    rep = llm.run(conn, model, checked_inputs(), limit=args.limit)
    for line in rep.notes:
        print(line)
    return 0 if not rep.failed else 1


def cmd_extract_sample(args: argparse.Namespace) -> int:
    from ..extract import evaluate as ev

    rows = ev.sample(db.connect(args.db), args.n)
    ev.write_csv(rows, Path(args.out))
    by = {m: sum(r["method"] == m for r in rows) for m in ("rules", "llm")}
    print(f"wrote {len(rows)} facts to {args.out} ({by['rules']} rules, {by['llm']} local model). "
          "Mark the correct column y or n, then run: mountain extract precision --file " + args.out)
    return 0


def cmd_extract_precision(args: argparse.Namespace) -> int:
    from ..extract import evaluate as ev

    for p in ev.precision(Path(args.file)):
        print(p.line())
    return 0


def cmd_extract_compare(args: argparse.Namespace) -> int:
    from ..extract import evaluate as ev

    for k, v in ev.compare(db.connect(args.db)).items():
        print(f"{k:18} {v}")
    return 0


def cmd_extract_facts(args: argparse.Namespace) -> int:
    conn = db.connect(args.db)
    rows = conn.execute("""SELECT f.kind, f.ref, f.label, f.aspect, f.peak_id, f.peak_how, f.quote, r.model
                           FROM llm_facts f JOIN llm_reads r USING (read_id) ORDER BY r.read_utc DESC LIMIT ?""",
                        (args.limit,)).fetchall()
    for kind, ref, label, aspect, peak, how, quote, model in rows:
        print(f"{label:9} {aspect or '-':3} {peak or '-':20} ({how or 'no peak'})  \"{quote}\"\n    {kind} {ref}  [{model}]")
    print(f"{len(rows)} facts shown")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    from .. import search as sr

    conn = db.connect(args.db)
    if args.rebuild:
        sr.ensure_index(conn, force=True)
    hits = sr.search(conn, " ".join(args.query), kind=args.kind, peak_id=args.peak, since=args.since, limit=args.limit)
    for h in hits:
        where = f" · {h.peak_id}" if h.peak_id else ""
        print(f"{h.day or '':10}  {h.kind:11} {h.title}{where}")
        if h.snippet:
            print(f"    {h.snippet}")
        if h.url:
            print(f"    {h.url}")
    n = sr.counts(conn)
    print(f"{len(hits)} results; index holds " + ", ".join(f"{n.get(k, 0)} {k}" for k in sr.KINDS))
    return 0


def add_commands(sub) -> None:
    avcan = sub.add_parser("avcan", help="Avalanche Canada official forecasts").add_subparsers(dest="action", required=True)
    af = avcan.add_parser("forecasts", help="fetch forecast areas and current forecasts; map peaks to areas")
    af.add_argument("--raw-dir", default="data/raw/avcan")
    af.set_defaults(func=cmd_avcan_forecasts)
    am = avcan.add_parser("min", help="Mountain Information Network reports inside our regions (31-day windows)")
    am.add_argument("--since", required=True, help="first observation day YYYY-MM-DD")
    am.add_argument("--until", help="last observation day YYYY-MM-DD (default: today UTC)")
    am.add_argument("--raw-dir", default="data/raw/min")
    am.add_argument("--refresh", action="store_true", help="fetch details again for reports already stored")
    am.set_defaults(func=cmd_avcan_min)

    obs = sub.add_parser("obs", help="field observations").add_subparsers(dest="action", required=True)
    ol = obs.add_parser("load", help="check and load observation TOML files")
    ol.add_argument("files", nargs="+")
    ol.set_defaults(func=cmd_obs_load)

    labels = sub.add_parser("labels", help="wind-effect label candidates from MIN reports").add_subparsers(
        dest="action", required=True)
    labels.add_parser("propose", help="run the rules over stored MIN reports").set_defaults(func=cmd_labels_propose)
    labels.add_parser("stats", help="counts by review status and label").set_defaults(func=cmd_labels_stats)
    labels.add_parser("promote", help="turn accepted candidates into observations").set_defaults(func=cmd_labels_promote)

    web = sub.add_parser("web", help="public mountain reports from websites cleared in the source registry").add_subparsers(
        dest="action", required=True)
    ws = web.add_parser("sources", help="every website in the registry, whether it may be crawled and why")
    ws.add_argument("--registry", default="data/sources/web_sources.toml")
    ws.set_defaults(func=cmd_web_sources)
    wc = web.add_parser("crawl", help="new reports from one source (robots.txt obeyed, one request per 10 s)")
    wc.add_argument("--source", default="web_mcr")
    wc.add_argument("--history", type=int, default=0, help="also read up to N older reports not yet stored")
    wc.add_argument("--if-due", action="store_true", help="crawl only if the storm-aware interval has passed")
    wc.add_argument("--registry", default="data/sources/web_sources.toml")
    wc.add_argument("--raw-dir", default="data/raw/web")
    wc.set_defaults(func=cmd_web_crawl)
    wr = web.add_parser("reparse", help="facts again from cached raw pages after a rule change (no requests)")
    wr.add_argument("--source", default="all")
    wr.add_argument("--registry", default="data/sources/web_sources.toml")
    wr.add_argument("--raw-dir", default="data/raw/web")
    wr.set_defaults(func=cmd_web_reparse)
    wf = web.add_parser("facts", help="newest wind facts found in stored reports, with quotes and links")
    wf.add_argument("--limit", type=int, default=30)
    wf.set_defaults(func=cmd_web_facts)

    cap = sub.add_parser("capture", help="posts you paste by hand (private; facts by the phrase rules)").add_subparsers(
        dest="action", required=True)
    ca = cap.add_parser("add", help="store one pasted post: text kept privately in data/raw/captures/, facts in the database")
    ca.add_argument("--text")
    ca.add_argument("--file", help="a UTF-8 text file holding the post")
    ca.add_argument("--url")
    ca.add_argument("--platform", default="other", choices=("facebook", "instagram", "forum", "email", "website", "other"))
    ca.add_argument("--author")
    ca.add_argument("--posted", help="YYYY-MM-DD the post was published")
    ca.add_argument("--trip-date", help="YYYY-MM-DD the poster was out")
    ca.add_argument("--peak", help="peak_id, when the post is about one peak")
    ca.add_argument("--note")
    ca.add_argument("--raw-dir", default="data/raw/captures")
    ca.set_defaults(func=cmd_capture_add)
    ci = cap.add_parser("import", help="store the posts saved with the browser button (extension/capture-button)")
    ci.add_argument("--inbox", help="folder the button saves to (default: Downloads/MountainCaptures)")
    ci.add_argument("--raw-dir", default="data/raw/captures")
    ci.set_defaults(func=cmd_capture_import)
    cl = cap.add_parser("list", help="newest captures with their facts")
    cl.add_argument("--limit", type=int, default=20)
    cl.set_defaults(func=cmd_capture_list)
    cr = cap.add_parser("reextract", help="facts again from every capture's saved text (after a rule change)")
    cr.set_defaults(func=cmd_capture_reextract)

    exa = sub.add_parser("extract", help="wind facts from a local language model, and how often each method is right").add_subparsers(
        dest="action", required=True)
    el = exa.add_parser("llm", help="the local model (LM Studio, this PC only) reads texts allowed to go to a model")
    el.add_argument("--model", default="openai/gpt-oss-20b")
    el.add_argument("--base-url", default="http://localhost:1234/v1")
    el.add_argument("--kind", default="all", choices=("all", "web_report", "capture", "min"))
    el.add_argument("--limit", type=int, help="read at most this many new texts")
    el.add_argument("--raw-dir", default="data/raw/web")
    el.set_defaults(func=cmd_extract_llm)
    ef = exa.add_parser("facts", help="newest facts the local model proposed (quotes checked against the text)")
    ef.add_argument("--limit", type=int, default=30)
    ef.set_defaults(func=cmd_extract_facts)
    ec = exa.add_parser("compare", help="rules and local model on the same texts")
    ec.set_defaults(func=cmd_extract_compare)
    es = exa.add_parser("sample", help="a CSV of facts from each method for you to mark right or wrong")
    es.add_argument("--n", type=int, default=30, help="facts per method")
    es.add_argument("--out", default="data/processed/extract_check.csv")
    es.set_defaults(func=cmd_extract_sample)
    ep = exa.add_parser("precision", help="precision per method from your marked CSV, with a 95%% interval")
    ep.add_argument("--file", default="data/processed/extract_check.csv")
    ep.set_defaults(func=cmd_extract_precision)

    se = sub.add_parser("search", help="search peaks, web reports, MIN reports and observations (titles, places, quotes)")
    se.add_argument("query", nargs="+", help="words that must all appear; word* matches a prefix")
    se.add_argument("--kind", choices=("peak", "web_report", "min_report", "observation", "capture"))
    se.add_argument("--peak", help="only results tied to this peak_id")
    se.add_argument("--since", help="only results dated on or after YYYY-MM-DD")
    se.add_argument("--limit", type=int, default=20)
    se.add_argument("--rebuild", action="store_true", help="rebuild the index first (it also rebuilds itself on change)")
    se.set_defaults(func=cmd_search)
