"""Opening and upgrading the database: several openers at once, broken steps, and what a row may hold."""

import sqlite3
import threading
from datetime import UTC, datetime

import pytest

from mountain_software import db

T = "2026-12-19T12:00:00Z"


def version(conn):
    return conn.execute("PRAGMA user_version").fetchone()[0]


def test_several_programs_may_open_a_new_database_at_once(tmp_path):
    """The service, a page of the app and a command can all start after an update."""
    path, errors, ready = tmp_path / "new.sqlite", [], threading.Barrier(6)

    def open_it():
        ready.wait(10)
        try:
            db.connect(path).close()
        except sqlite3.Error as exc:
            errors.append(str(exc))

    threads = [threading.Thread(target=open_it, daemon=True) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    assert version(db.connect(path)) == len(db.MIGRATIONS)


def test_a_step_finished_by_another_program_is_not_run_again(tmp_path):
    path = tmp_path / "x.sqlite"
    db.connect(path).close()
    conn = sqlite3.connect(path)
    db.apply_step(conn, 1, db.MIGRATIONS[0])  # would fail with "table regions already exists"
    assert version(conn) == len(db.MIGRATIONS) and not conn.in_transaction


def test_a_failed_step_leaves_no_open_transaction(tmp_path, monkeypatch):
    path = tmp_path / "x.sqlite"
    db.connect(path).close()
    good = len(db.MIGRATIONS)
    conn = sqlite3.connect(path)
    with pytest.raises(sqlite3.OperationalError):
        db.apply_step(conn, good + 1, "CREATE TABLE extra (a INT); CREATE TABLE regions (b INT);")
    assert not conn.in_transaction and version(conn) == good
    assert "extra" not in db.table_names(conn)
    with sqlite3.connect(path, timeout=0.1) as other:  # nothing holds the file
        other.execute("CREATE TABLE later (a INT)")


def test_statements_keep_triggers_and_quoted_semicolons_whole():
    sql = """
    -- a comment; with a semicolon
    CREATE TABLE a (x TEXT DEFAULT ';');
    CREATE TRIGGER t AFTER INSERT ON a BEGIN DELETE FROM a WHERE x = '1'; DELETE FROM a WHERE x = '2'; END;
    CREATE INDEX i ON a (x)
    """
    parts = list(db.statements(sql))
    assert len(parts) == 3 and parts[1].strip().startswith("CREATE TRIGGER") and parts[1].strip().endswith("END;")


def test_stepwise_upgrade_gives_the_same_schema_as_a_script(tmp_path):
    script = sqlite3.connect(":memory:")
    for sql in db.MIGRATIONS:
        script.executescript(sql)
    mine = db.connect(tmp_path / "m.sqlite")
    dump = "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY 1, 2"
    assert [tuple(r) for r in mine.execute(dump)] == script.execute(dump).fetchall()


# --- migration 23 -----------------------------------------------------------------------------

def add_report(conn, **kw):
    row = {"url": "https://x.test/1", "source_id": "web_mcr", "report_key": "1", "fetched_utc": T, "parser_version": "t",
           "lat": 51.0, "lon": -116.0, "published_date": "2026-12-15", "observed_date": None, **kw}
    conn.execute(f"INSERT INTO web_reports ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


def add_min(conn, **kw):
    conn.execute("INSERT OR IGNORE INTO regions (region_id, name) VALUES ('r', 'R')")
    row = {"submission_id": "s", "observed_utc": T, "published_utc": T, "lat": 51.0, "lon": -116.0, "region_id": "r",
           "title": "", "url": "u", "obs_types": "quick", "wind_json": "{}", "image_count": 0, "raw_path": "p",
           "fetched_utc": T, "method_version": "t", **kw}
    conn.execute(f"INSERT INTO min_submissions ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


BAD_PLACES = [{"lat": 91.0}, {"lon": -181.0}, {"lat": "n/a"}]


@pytest.mark.parametrize("bad", [*BAD_PLACES, {"published_date": "2026-02-31"}, {"observed_date": "Dec 2"}, {"observed_date": ""}])
def test_web_reports_hold_real_places_and_days(conn, bad):
    add_report(conn)
    add_report(conn, url="https://x.test/2", report_key="2", lat=None, lon=None, published_date=None)  # unknown is fine
    with pytest.raises(sqlite3.IntegrityError, match="web_reports"):
        add_report(conn, url="https://x.test/3", report_key="3", **bad)
    column, value = next(iter(bad.items()))
    with pytest.raises(sqlite3.IntegrityError, match="web_reports"):
        conn.execute(f"UPDATE web_reports SET {column} = ?", (value,))


@pytest.mark.parametrize("bad", [*BAD_PLACES, {"observed_utc": "2026-12-19"}, {"observed_utc": "2026-12-19T12:00:00-07:00"},
                                 {"published_utc": "2026-02-31T00:00:00Z"}])
def test_min_reports_hold_real_places_and_utc_times(conn, bad):
    add_min(conn)
    add_min(conn, submission_id="s2", published_utc=None)
    with pytest.raises(sqlite3.IntegrityError, match="min_submissions"):
        add_min(conn, submission_id="s3", **bad)


def test_the_newest_run_is_found_through_an_index(conn):
    plan = " ".join(r[3] for r in conn.execute(
        "EXPLAIN QUERY PLAN SELECT MAX(issue_time_utc) FROM forecast_snapshots WHERE product = 'single_run' AND issue_time_utc <= ?", (T,)))
    assert "forecast_snapshots_issue" in plan


def test_scoring_weather_still_uses_its_own_index(conn):
    """An index on (product, issue_time_utc) made this query 40 times slower on the real database (D93)."""
    plan = " ".join(r[3] for r in conn.execute(
        """EXPLAIN QUERY PLAN SELECT snowfall_cm FROM forecast_snapshots WHERE cell_id = ? AND product = 'single_run'
           AND valid_time_utc > ? AND valid_time_utc <= ? AND issue_time_utc <= ? ORDER BY valid_time_utc, issue_time_utc DESC""",
        (1, T, T, T)))
    assert "cell_id=?" in plan


def test_times_without_a_zone_are_refused():
    from mountain_software import times

    assert times.from_text(times.to_text(datetime(2026, 12, 25, 6, tzinfo=UTC))) == datetime(2026, 12, 25, 6, tzinfo=UTC)
    with pytest.raises(ValueError, match="time zone"):
        times.to_text(datetime(2026, 12, 25, 6))
    with pytest.raises(ValueError):
        times.from_text("2026-12-25 06:00")
