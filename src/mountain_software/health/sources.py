"""Source registry and run log.

Analogy: a hut logbook. Every party (collector run) signs in with when it
started, when it finished, how much it carried down (rows written) and how
it went. A party that turned around still signs the book: a failed run
writes its row too, so a gap in the data always has an explanation.

``data_sources`` (seeded by migration 10) lists each source with its
licence and terms. ``source_runs`` holds one row per run.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

STATUSES = ("ok", "partial", "failed")


def _stamp(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class RunLog:
    """What one run reports about itself. Set by the caller inside :func:`logged_run`."""

    source_id: str
    label: str
    started: datetime
    rows_written: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    tracked: list[Any] = field(default_factory=list)

    def from_report(self, report: Any) -> None:
        """Copy rows, errors and notes from a finished collector ``Report``."""
        self.rows_written += int(getattr(report, "rows_written", 0) or 0)
        self.errors += list(getattr(report, "errors", []) or [])
        self.notes += list(getattr(report, "notes", []) or [])

    def track(self, report: Any) -> Any:
        """Follow a ``Report`` while it fills; its counts are read when the run ends.

        This is how a run that crashes halfway still records the rows it had
        already written (status ``partial``, not ``failed`` with 0 rows).
        Returns the report, for chaining.
        """
        if not any(r is report for r in self.tracked):
            self.tracked.append(report)
        return report

    def _absorb_tracked(self) -> None:
        for report in self.tracked:
            self.from_report(report)
        self.tracked = []

    @property
    def status(self) -> str:
        """ok: no errors. partial: errors, but some rows were written. failed: errors and nothing written."""
        if not self.errors:
            return "ok"
        return "partial" if self.rows_written > 0 else "failed"

    def message(self) -> str:
        parts = [self.label] if self.label else []
        parts += [f"error: {e}" for e in self.errors]
        parts += [f"note: {n}" for n in self.notes]
        return "; ".join(parts)


def _write(conn: sqlite3.Connection, run: RunLog, status: str, message: str, finished: datetime) -> int:
    if status not in STATUSES:
        raise ValueError(f"unknown run status {status!r}")
    with conn:
        cur = conn.execute(
            """INSERT INTO source_runs (source_id, started_utc, finished_utc, rows_written, status, message)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (run.source_id, _stamp(run.started), _stamp(finished), run.rows_written, status, message or None),
        )
    return int(cur.lastrowid)


@contextmanager
def logged_run(
    conn: sqlite3.Connection, source_id: str, label: str = "", clock=lambda: datetime.now(UTC)
) -> Iterator[RunLog]:
    """Record exactly one ``source_runs`` row for the code inside the block.

    On an exception the row records the error text and the exception is
    raised again so callers still see it. The status is ``partial`` when a
    tracked report (``run.track``) shows rows already written, else ``failed``.
    """
    run = RunLog(source_id, label, clock())
    try:
        yield run
    except BaseException as exc:
        run._absorb_tracked()
        run.errors.append(f"{type(exc).__name__}: {exc}")
        # partial when rows were stored before the error, failed when none were
        _write(conn, run, run.status, run.message(), clock())
        raise
    run._absorb_tracked()
    _write(conn, run, run.status, run.message(), clock())


def sources_summary(conn: sqlite3.Connection) -> list[dict]:
    """Every registered source with its newest run (or None)."""
    rows = conn.execute(
        """SELECT s.source_id, s.name, s.licence, s.terms_note,
                  r.finished_utc, r.status, r.rows_written, r.message,
                  (SELECT COUNT(*) FROM source_runs x WHERE x.source_id = s.source_id) AS runs
           FROM data_sources s
           LEFT JOIN source_runs r ON r.run_id = (
               SELECT run_id FROM source_runs y WHERE y.source_id = s.source_id
               ORDER BY y.finished_utc DESC, y.run_id DESC LIMIT 1)
           ORDER BY s.source_id"""
    ).fetchall()
    return [
        {
            "source_id": r[0], "name": r[1], "licence": r[2], "terms_note": r[3], "last_run_utc": r[4],
            "last_status": r[5], "last_rows": r[6], "last_message": r[7], "runs": r[8],
        }
        for r in rows
    ]
