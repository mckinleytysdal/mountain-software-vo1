"""Add a route from an uploaded GPX file (P3-03).

Steps, each checked before the next:

1. read the GPX from memory and process it the same way ``routes load`` does
   (a file that cannot be read is refused before anything is written);
2. refuse a file whose SHA-256 fingerprint is already in the manifest or the
   database (the same track uploaded twice), and a route_id already used;
3. save it to ``data/routes/own/`` or ``data/routes/third_party/`` (both
   git-ignored, so an upload is never committed by accident);
4. append a ``[[routes]]`` block to the manifest with
   ``committed_to_repo = false`` and check that the whole manifest still parses;
5. load it with the normal route loader.

If step 4 fails, the saved file and the manifest are put back as they were.

A SHA-256 hash is a file's fingerprint: change one byte and it changes
completely, so equal fingerprints mean the same file.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import gpx as gpxmod
from .routes import DEFAULT_MANIFEST, ProcessedTrack, load_all, load_manifest, process_track

SOURCE_KINDS = {"own": "own", "third_party": "third_party"}
ROUTE_SHAPES = ("one_way", "out_and_back", "loop")


class UploadError(ValueError):
    pass


@dataclass(frozen=True)
class UploadResult:
    route_id: str
    file: Path
    sha256: str
    processed: ProcessedTrack


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _known_hashes(manifest: dict, routes_dir: Path, conn: sqlite3.Connection | None) -> dict[str, str]:
    out = {}
    for r in manifest.get("routes", []):
        path = routes_dir / r["file"]
        if path.exists():
            out[gpxmod.file_sha256(path)] = r["route_id"]
    if conn is not None:
        out.update({h: rid for h, rid in conn.execute("SELECT file_sha256, route_id FROM route_sources")})
    return out


def manifest_block(entry: dict) -> str:
    lines = ["", "[[routes]]"]
    for k, v in entry.items():
        if v is None:
            continue
        if isinstance(v, bool):
            text = "true" if v else "false"
        elif isinstance(v, (int, float)):
            text = repr(v)
        else:
            text = json.dumps(str(v), ensure_ascii=False)  # a JSON string is a valid TOML basic string
        lines.append(f"{k} = {text}")
    return "\n".join(lines) + "\n"


def add_route(
    data: bytes,
    *,
    name: str,
    region_id: str,
    source_kind: str,
    source: str,
    terms_note: str,
    route_shape: str = "one_way",
    peak_id: str | None = None,
    source_url: str = "",
    route_id: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST,
    conn: sqlite3.Connection | None = None,
    today: str | None = None,
) -> UploadResult:
    """Check, save, add to the manifest and (with ``conn``) load one uploaded track."""
    if source_kind not in SOURCE_KINDS:
        raise UploadError("source must be 'own' (your own recording) or 'third_party' (anyone else's track)")
    if route_shape not in ROUTE_SHAPES:
        raise UploadError(f"route shape must be one of {', '.join(ROUTE_SHAPES)}")
    for label, value in (("route name", name), ("source", source), ("terms note", terms_note)):
        if not value.strip():
            raise UploadError(f"{label} is required")
    route_id = slug(route_id or name)
    if not route_id:
        raise UploadError("route name needs at least one letter or digit")
    try:
        processed = process_track(gpxmod.parse_gpx(data))
    except Exception as exc:
        raise UploadError(f"the file could not be read as a GPX track: {exc}") from exc
    if len(processed.route_points) < 2:
        raise UploadError("the track has fewer than 2 usable points")

    routes_dir = manifest_path.parent
    manifest = load_manifest(manifest_path)
    if route_id in {r["route_id"] for r in manifest.get("routes", [])}:
        raise UploadError(f"route_id '{route_id}' is already in the manifest; choose another name")
    if region_id not in {r["region_id"] for r in manifest.get("regions", [])}:
        raise UploadError(f"unknown region '{region_id}'")
    if peak_id and peak_id not in {p["peak_id"] for p in manifest.get("peaks", [])}:
        raise UploadError(f"unknown peak '{peak_id}'")
    sha = hashlib.sha256(data).hexdigest()
    seen = _known_hashes(manifest, routes_dir, conn)
    if sha in seen:
        raise UploadError(f"this exact file is already loaded as route '{seen[sha]}' (same SHA-256 fingerprint)")

    rel = Path(SOURCE_KINDS[source_kind]) / f"{route_id}_{sha[:8]}.gpx"
    path = routes_dir / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "route_id": route_id,
        "name": name.strip(),
        "region_id": region_id,
        "peak_id": peak_id or None,
        "route_shape": route_shape,
        "file": rel.as_posix(),
        "source": source.strip(),
        "source_url": source_url.strip(),
        "download_date": today or datetime.now(UTC).date().isoformat(),
        "terms_note": terms_note.strip(),
        "redistribution_allowed": False,
        "committed_to_repo": False,
        "notes": "Added from the app upload form.",
    }
    before = manifest_path.read_bytes()
    eol = "\r\n" if b"\r\n" in before else "\n"  # keep the file's own line endings
    with open(path, "xb") as fh:  # "x": never overwrite a file
        fh.write(data)
    try:
        with open(manifest_path, "a", encoding="utf-8", newline=eol) as fh:
            fh.write(manifest_block(entry))
        load_manifest(manifest_path)
    except Exception as exc:
        manifest_path.write_bytes(before)  # byte for byte as it was
        path.unlink()  # the file this call just saved
        raise UploadError(f"the manifest entry did not check out, nothing was added: {exc}") from exc
    if conn is not None:
        result = load_all(conn, manifest_path)
        processed = result.loaded.get(route_id, processed)
    return UploadResult(route_id, path, sha, processed)
