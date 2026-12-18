"""The app's 'Where we are' checklist is computed from the database (regression: one item was hard-coded done)."""

from mountain_software.viewer.data import status_checks
from test_health import add_exposure, add_route


def item(checks, name):
    return next(c for c in checks if c["item"].startswith(name))


def test_exposure_item_is_partial_without_stored_results(conn):
    add_route(conn, "north_victoria")
    c = item(status_checks(conn), "Exposure index")
    assert c["state"] == "partial" and "no B0/M1 results" in c["detail"]
    r = item(status_checks(conn), "Route points")
    assert r["state"] == "partial" and r["detail"].startswith("1 of 4 routes loaded")


def test_exposure_item_needs_both_methods(conn):
    add_route(conn, "north_victoria")
    add_exposure(conn, "north_victoria", "M1", "2026-10-16T18:00:00Z")
    assert item(status_checks(conn), "Exposure index")["state"] == "partial"
    add_exposure(conn, "north_victoria", "B0", "2026-10-16T18:00:00Z")
    c = item(status_checks(conn), "Exposure index")
    assert c["state"] == "done"
    assert c["detail"] == "north_victoria (newest window ends 2026-10-16T18:00:00Z)"
