"""Fetching from api.avalanche.ca, with an injectable fetch function for tests.

A fetcher is any function ``fetch(url) -> bytes`` (the response body). Tests
pass a fake that returns saved fixture bytes; ``http_fetch`` is the real one.
Every response is saved byte for byte to ``data/raw/avcan/`` (git-ignored),
with its SHA-256, before anything is parsed.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..net import with_retry

BASE_URL = "https://api.avalanche.ca/forecasts/en"
PRODUCTS_URL = f"{BASE_URL}/products"
AREAS_URL = f"{BASE_URL}/areas"
METADATA_URL = f"{BASE_URL}/metadata"
DEFAULT_RAW_DIR = Path("data/raw/avcan")
USER_AGENT = "mountain-software-research/0.1 (public research project; https://github.com/mckinleytysdal/mountain-software-vo1)"

Fetch = Callable[[str], bytes]


class AvcanError(RuntimeError):
    """A request to Avalanche Canada failed or returned something that is not JSON."""


def http_fetch(url: str, timeout: float = 60.0) -> bytes:
    """The response body. Short trouble is retried; what remains is an :class:`AvcanError`."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})

    def call() -> bytes:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()

    try:
        return with_retry(call, url)
    except (OSError, http.client.HTTPException) as exc:  # URLError and time-outs are OSErrors
        raise AvcanError(f"{url}: {type(exc).__name__}: {exc}") from exc


def decode_json(body: bytes, url: str, raw_path: Path) -> Any:
    """The parsed body, or an :class:`AvcanError` that says where the raw one was kept."""
    try:
        return json.loads(body)
    except ValueError as exc:  # not JSON, or not even text
        raise AvcanError(f"{url}: response is not JSON ({exc}); raw body kept at {raw_path}") from exc


@dataclass(frozen=True)
class Saved:
    data: Any
    raw_path: Path
    sha256: str


def fetch_and_save(fetch: Fetch, url: str, name: str, raw_dir: Path, now: datetime) -> Saved:
    """Fetch one endpoint, save the body unchanged as ``<name>_<UTC stamp>.json``, then parse it."""
    body = fetch(url)
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{name}_{now.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_bytes(body)
    return Saved(decode_json(body, url, path), path, hashlib.sha256(body).hexdigest())
