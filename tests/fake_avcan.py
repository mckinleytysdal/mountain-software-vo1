"""A pretend api.avalanche.ca: serves the trimmed fixtures in tests/fixtures/avcan/, offline."""

from __future__ import annotations

import json
from pathlib import Path

from mountain_software.avcan.client import AREAS_URL, METADATA_URL, PRODUCTS_URL
from mountain_software.avcan.min import LIST_URL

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
        if url.startswith(LIST_URL + "?"):
            # Every window gets the same captured page (ids upsert, so repeats add no rows).
            return json.dumps(self.min_list(url)).encode("utf-8")
        if url.startswith(LIST_URL + "/"):
            return json.dumps(load("min_details.json")[url.rsplit("/", 1)[1]]).encode("utf-8")
        return (FIX / FILES[url]).read_bytes()

    def min_list(self, url: str) -> dict:
        return load("min_list.json")

    @property
    def min_list_calls(self) -> list[str]:
        return [u for u in self.calls if u.startswith(LIST_URL + "?")]


class FakeStations:
    """A pretend weather.prod.avalanche.ca: the station list and hourly measurements, made-up values."""

    def __init__(self, missing: set | None = None, broken: set | None = None):
        self.calls: list[tuple[str, dict | None]] = []
        self.missing = missing or set()  # station ids left out of the station list
        self.broken = broken or set()  # station ids whose measurements request fails

    def __call__(self, url: str, params: dict | None = None):
        from datetime import datetime, timedelta

        from mountain_software.validation.stations import STATIONS

        self.calls.append((url, params))
        if url.endswith("/stations"):
            return [{"stationId": s["station_id"], "name": s["name"], "latitude": 51.0 + i, "longitude": -116.0,
                     "elevation": 2500, "source": "test", "externalId": f"X{i}"}
                    for i, s in enumerate(STATIONS) if s["station_id"] not in self.missing]
        sid = int(url.rsplit("/", 2)[1])
        if sid in self.broken:
            raise TimeoutError(f"station {sid}: read timed out")
        t = datetime.fromisoformat(params["fromDate"].replace("Z", "+00:00"))
        t1 = datetime.fromisoformat(params["toDate"].replace("Z", "+00:00"))
        out = []
        while t <= t1:
            out.append({"stationId": sid, "measurementDateTime": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "airTempAvg": -5.0,
                        "windSpeedAvg": 30.0, "windDirAvg": 250, "windSpeedGust": 45.0, "relativeHumidity": 80})
            t += timedelta(hours=1)
        return out
