"""Phase 6: polite collection of public mountain reports (P6-01, D78).

- ``registry``: the websites that may be read, with what their terms and robots.txt say.
- ``polite``: the only way this package fetches a page: robots.txt obeyed, one request per
  host every ``crawl_delay_s`` (never under 5 s), an honest User-Agent, every fetch logged.
- ``facts``: P3-02 phrase rules on a report's text; facts keep a 200-character quote and a peak.
- ``crawl``: the loop every site shares: fetch, log, parse, store; one bad page never stops it.
- ``page``: text, dates and map points out of HTML; None for anything malformed.
- ``mcr``, ``explor8ion``: one adapter per website: where its list is and how to read its pages.
- ``store``: links, metadata and facts into ``web_reports`` and ``web_facts``.
- ``cadence``: how often to crawl: faster when the model shows a storm over the peaks.
"""
