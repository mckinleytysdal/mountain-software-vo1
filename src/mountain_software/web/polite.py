"""The polite fetcher (P6-01, D78): every page the crawler reads goes through here.

Rules, all tested offline with a fake transport:

- robots.txt is read once per host per run (Python's ``urllib.robotparser``). A missing
  robots.txt (404) allows everything, as the standard says; any other failure to read it
  (network error, 5xx) refuses the host for this run.
- One request per host every ``delay_s`` seconds, or longer when robots.txt asks
  (``Crawl-delay``). Never under 5 s.
- The User-Agent names the project and links to it.
- A disallowed URL raises :class:`Disallowed`; nothing is requested.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .registry import MIN_DELAY_S

USER_AGENT = "mountain-software/0.1 (research; +https://github.com/mckinleytysdal/mountain-software-vo1)"
AGENT_TOKEN = "mountain-software"
TIMEOUT_S = 60

# transport(url, headers) -> (http_status, body bytes). Raises on network failure.
Transport = Callable[[str, dict], tuple[int, bytes]]


class Disallowed(RuntimeError):
    """robots.txt (or an unreadable robots.txt) does not let us fetch this URL."""


def urllib_transport(url: str, headers: dict) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_S) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""


@dataclass
class _Host:
    robots: urllib.robotparser.RobotFileParser | None
    delay_s: float
    last: float | None = None


@dataclass
class PoliteFetcher:
    delay_s: float = 10.0
    transport: Transport = urllib_transport
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    user_agent: str = USER_AGENT
    requests: int = 0
    _hosts: dict[str, _Host] = field(default_factory=dict)

    def _host(self, url: str) -> _Host:
        parts = urlsplit(url)
        key = f"{parts.scheme}://{parts.netloc}"
        if key in self._hosts:
            return self._hosts[key]
        host = _Host(robots=None, delay_s=max(MIN_DELAY_S, self.delay_s))
        self._hosts[key] = host
        self._wait(host)
        try:
            status, body = self.transport(key + "/robots.txt", {"User-Agent": self.user_agent})
        except Exception:  # noqa: BLE001 - any failure to read robots.txt refuses the host
            status, body = None, b""
        self.requests += 1
        host.last = self.clock()
        rp = urllib.robotparser.RobotFileParser()
        if status == 200:
            rp.parse(body.decode("utf-8", "replace").splitlines())
            delay = rp.crawl_delay(AGENT_TOKEN) or rp.crawl_delay("*")
            if delay:
                host.delay_s = max(host.delay_s, float(delay))
            host.robots = rp
        elif status in (404, 410):
            rp.parse([])  # no robots.txt: everything allowed
            host.robots = rp
        else:
            host.robots = None  # unreadable: refuse this host for the run
        return host

    def _wait(self, host: _Host) -> None:
        if host.last is not None:
            gap = host.delay_s - (self.clock() - host.last)
            if gap > 0:
                self.sleep(gap)

    def allowed(self, url: str) -> bool:
        host = self._host(url)
        return host.robots is not None and host.robots.can_fetch(AGENT_TOKEN, url)

    def get(self, url: str) -> tuple[int, bytes]:
        host = self._host(url)
        if host.robots is None:
            raise Disallowed(f"robots.txt for {url} could not be read; host skipped this run")
        if not host.robots.can_fetch(AGENT_TOKEN, url):
            raise Disallowed(f"robots.txt disallows {url}")
        self._wait(host)
        try:
            return self.transport(url, {"User-Agent": self.user_agent})
        finally:
            self.requests += 1
            host.last = self.clock()
