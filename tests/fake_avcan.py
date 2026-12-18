"""A pretend api.avalanche.ca: serves the trimmed fixtures in tests/fixtures/avcan/, offline."""

from __future__ import annotations

import json
from pathlib import Path

from mountain_software.avcan.client import AREAS_URL, METADATA_URL, PRODUCTS_URL

FIX = Path(__file__).parent / "fixtures" / "avcan"
FILES = {AREAS_URL: "areas.json", METADATA_URL: "metadata.json", PRODUCTS_URL: "products.json"}


def load(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakeAvcan:
    def __init__(self, overrides: dict | None = None, fail: set | None = None):
        self.calls: list[str] = []
        self.overrides = overrides or {}  # url -> python object to serve instead of the fixture
        self.fail = fail or set()

    def __call__(self, url: str) -> bytes:
        self.calls.append(url)
        if url in self.fail:
            raise TimeoutError(f"{url}: read timed out")
        if url in self.overrides:
            return json.dumps(self.overrides[url]).encode("utf-8")
        return (FIX / FILES[url]).read_bytes()
