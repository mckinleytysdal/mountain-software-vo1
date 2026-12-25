"""SQLite database: opening it and bringing its schema up to date.

Analogy: the database is a trip logbook with several sheets (tables). Each
sheet has fixed columns. A "primary key" is the column (or columns) that
names one row uniquely, like a route name plus marker number. A "foreign
key" says "this value must exist on another sheet", like "every route must
belong to a region that is listed on the regions sheet".

The schema grows one module at a time. Each step is a "migration": a block
of SQL applied once, in order (``schema.MIGRATIONS``). SQLite keeps the number
of the last applied step in ``PRAGMA user_version``, so running ``connect``
again never re-applies a step.

All times are stored as ISO 8601 text in UTC, e.g. ``2026-10-16T10:59:00Z``.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path

from .schema import MIGRATIONS

DEFAULT_DB_PATH = Path("data/processed/mountain.sqlite")
BUSY_TIMEOUT_S = 30.0  # wait this long for another writer before "database is locked"

log = logging.getLogger(__name__)


def connect(path: Path | str = DEFAULT_DB_PATH, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open (or create) the database and bring its schema up to date.

    ``check_same_thread=False`` is for the Streamlit app, which keeps one cached
    connection while each rerun of the page may run on a different thread.
    """
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=check_same_thread, timeout=BUSY_TIMEOUT_S)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if str(path) != ":memory:":
            _use_wal(conn)
        migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


def _use_wal(conn: sqlite3.Connection) -> None:
    """Write-ahead log: readers keep reading while one collector writes (P6-11).

    The mode is stored in the file, so only the first opener ever switches it. SQLite does
    not wait for other openers during the switch, so we try again until they are done.
    """
    if conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
        return
    deadline = time.monotonic() + BUSY_TIMEOUT_S
    while True:
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            return
        except sqlite3.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def _version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def statements(sql: str) -> Iterator[str]:
    """The single statements of a script. A semicolon inside a trigger, text or comment does not end one."""
    part = ""
    for piece in sql.split(";"):
        part += piece + ";"
        if sqlite3.complete_statement(part):
            yield part
            part = ""
    rest = part.rstrip("; \n\t")
    if rest:
        yield rest


def apply_step(conn: sqlite3.Connection, number: int, sql: str) -> None:
    """Run one migration unless another program has just done it.

    The schema change and the version number are saved together or not at all. ``BEGIN IMMEDIATE``
    takes the write lock before the version is read again, so two programs that open an old database
    at the same moment take turns. (``executescript`` cannot do this: it commits first.)
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        if _version(conn) < number:
            for statement in statements(sql):
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {number}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def migrate(conn: sqlite3.Connection) -> int:
    """Apply any migrations not yet applied. Returns the schema version."""
    current = _version(conn)
    if current > len(MIGRATIONS):
        log.warning("this database has schema version %d, newer than this code (%d): update the code", current, len(MIGRATIONS))
    for number, sql in enumerate(MIGRATIONS, start=1):
        if number > current:
            apply_step(conn, number, sql)
    return _version(conn)


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {r[0] for r in rows}
