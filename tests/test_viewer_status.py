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


def test_exposure_item_lists_scored_summit_grids(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'R')")
    conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES ('p', 'P', 'r')")
    conn.execute("INSERT INTO peak_points (peak_id, point_id, ring, ring_m, lat, lon, method_version) VALUES ('p', 0, 0, 0, 51, -116, 't')")
    for m in ("B0", "M1"):
        conn.execute("""INSERT INTO peak_exposure_scores (peak_id, point_id, method, method_version, as_of_utc,
                        window_start_utc, window_end_utc, inputs_json, created_at_utc)
                        VALUES ('p', 0, ?, 'v', '2026-12-18T20:00:00Z', 'a', 'b', '{}', 'now')""", (m,))
    c = item(status_checks(conn), "Exposure index")
    assert c["state"] == "done" and c["detail"] == "p summit grid (newest window ends 2026-12-18T20:00:00Z)"


def test_many_scored_grids_are_counted_not_listed(conn):
    conn.execute("INSERT INTO regions (region_id, name) VALUES ('r', 'R')")
    for k in range(6):
        conn.execute("INSERT INTO peaks (peak_id, name, region_id) VALUES (?, 'P', 'r')", (f"p{k}",))
        conn.execute("INSERT INTO peak_points (peak_id, point_id, ring, ring_m, lat, lon, method_version) "
                     "VALUES (?, 0, 0, 0, 51, -116, 't')", (f"p{k}",))
        for m in ("B0", "M1"):
            conn.execute("""INSERT INTO peak_exposure_scores (peak_id, point_id, method, method_version, as_of_utc,
                            window_start_utc, window_end_utc, inputs_json, created_at_utc)
                            VALUES (?, 0, ?, 'v', ?, 'a', 'b', '{}', 'now')""",
                         (f"p{k}", m, f"2026-12-1{k}T00:00:00Z"))
    c = item(status_checks(conn), "Exposure index")
    assert c["detail"] == "0 route(s) and 6 summit grids scored; newest window ends 2026-12-15T00:00:00Z"
    w = item(status_checks(conn), "Weather collector")
    assert w["state"] == "partial" and w["detail"].startswith("weather stored for 0 of 1 regions")
