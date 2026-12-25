"""The always-on service (P6-11 to P6-13). A fake clock and fake processes; nothing real is started or scheduled."""

import sqlite3
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta

import pytest

from mountain_software import cli, db
from mountain_software.service import autostart, jobs as jb, publish as pub, run as sr

T0 = datetime(2026, 12, 25, 0, tzinfo=UTC)
FAST = jb.Job("fast", "Fast", ("x",), 1, 0.5, "a", 10, then=("late",))
SLOW = jb.Job("slow", "Slow", ("x",), 3, 1, "a", 10)
LATE = jb.Job("late", "Late", ("x",), 12, 12, "b", 10)


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


class Proc:
    def __init__(self, code):
        self.code, self.pid = code, 0

    def poll(self):
        return self.code


@pytest.fixture
def world(tmp_path, monkeypatch):
    clock, codes, started = Clock(), {}, []

    def start(job, now):
        started.append((job.name, now))
        return sr.Running(job, now, now + timedelta(minutes=job.timeout_min), Proc(codes.get(job.name, 0)), tmp_path / "none.log")

    monkeypatch.setattr(sr, "stop_tree", lambda p: started.append(("killed", clock())))

    def make(js=(FAST, SLOW, LATE), storm=False):
        return sr.Service(tmp_path / "s.sqlite", jobs=js, log_dir=tmp_path / "logs", clock=clock, start=start,
                          storm=lambda c, n: storm)

    return clock, codes, started, make


def go(service, clock, hours, step_min=5):
    end = clock.t + timedelta(hours=hours)
    while clock.t < end:
        service.tick()
        clock.t += timedelta(minutes=step_min)


def test_a_week_keeps_the_rhythm(world):
    clock, _, started, make = world
    go(make((SLOW, LATE)), clock, 24 * 7)
    n = [s[0] for s in started]
    assert 50 <= n.count("slow") <= 56 and 13 <= n.count("late") <= 14


def test_after_sleep_each_job_catches_up_once(world):
    clock, _, started, make = world
    s = make((SLOW,))
    go(s, clock, 1)
    started.clear()
    clock.t += timedelta(hours=10)
    go(s, clock, 1)
    assert [x[0] for x in started] == ["slow"]


def test_a_restart_remembers_what_is_due(world):
    clock, _, started, make = world
    s = make((SLOW,))
    go(s, clock, 0.5)
    s.close()
    started.clear()
    go(make((SLOW,)), clock, 0.5)
    assert started == []


def test_one_visitor_per_website(world):
    clock, codes, started, make = world
    codes["fast"] = None
    s = make((FAST, SLOW))
    s.tick()
    s.tick()
    assert [x[0] for x in started] == ["fast"]


def test_a_failing_job_backs_off_and_the_others_go_on(world):
    clock, codes, started, make = world
    codes["slow"] = 1
    s = make((SLOW, LATE))
    go(s, clock, 24, step_min=1)
    slow = [t for n, t in started if n == "slow"]
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(slow, slow[1:])]
    assert gaps[0] <= 3 and gaps[1] <= 7 and gaps[2] <= 32
    assert all(g <= 182 for g in gaps)
    assert [n for n, _ in started].count("late") == 2
    assert s.conn.execute("SELECT failures, last_ok_utc FROM service_jobs WHERE job='slow'").fetchone()["last_ok_utc"] is None


def test_a_hanging_job_is_stopped(world):
    clock, codes, started, make = world
    codes["fast"] = None
    s = make((FAST, LATE))
    go(s, clock, 0.5)
    assert "killed" in [n for n, _ in started]
    assert s.conn.execute("SELECT last_exit FROM service_jobs WHERE job='fast'").fetchone()[0] == 124


def test_success_brings_the_next_step_forward(world):
    clock, _, started, make = world
    s = make((FAST, LATE))
    go(s, clock, 3)
    assert [n for n, _ in started].count("late") >= 3


def test_storm_rhythm_is_faster(world):
    clock, _, started, make = world
    go(make((SLOW,), storm=True), clock, 6)
    assert len(started) >= 5


def test_only_one_service_at_a_time(tmp_path):
    lock = sr.Lock(tmp_path / "service.lock")
    assert sr.is_running(tmp_path)
    with pytest.raises(sr.AlreadyRunning):
        sr.Lock(tmp_path / "service.lock")
    lock.close()
    assert not sr.is_running(tmp_path)


def test_a_real_child_runs_hidden_and_its_last_line_is_kept(tmp_path):
    job = jb.Job("st", "Status", ("hrdps", "status"), 1, 1, "a", 5)
    r = sr.spawn(job, T0, tmp_path / "c.sqlite", tmp_path / "logs")
    assert r.process.wait(timeout=60) == 0
    assert '"hours": 0' in sr.last_line(r.log)


def test_stop_tree_ends_the_job_and_its_helpers():
    code = "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code])
    sr.stop_tree(p)
    assert p.poll() is not None


def test_readers_do_not_wait_for_a_writer(tmp_path):
    a, b = db.connect(tmp_path / "w.sqlite"), db.connect(tmp_path / "w.sqlite")
    a.execute("BEGIN IMMEDIATE")
    a.execute("INSERT INTO service_jobs (job, next_due_utc) VALUES ('x', 'y')")
    assert b.execute("SELECT COUNT(*) FROM service_jobs").fetchone()[0] == 0
    done = []

    def write():
        c = db.connect(tmp_path / "w.sqlite")
        with c:
            c.execute("INSERT INTO service_jobs (job, next_due_utc) VALUES ('z', 'y')")
        done.append(1)

    t = threading.Thread(target=write)
    t.start()
    a.commit()
    t.join(20)
    assert done and b.execute("SELECT COUNT(*) FROM service_jobs").fetchone()[0] == 2


def test_backup_is_checked_and_seven_are_kept(tmp_path):
    db.connect(tmp_path / "b.sqlite").close()
    (tmp_path / "copies").mkdir()
    (tmp_path / "copies" / "mine.sqlite").write_text("not ours")
    for d in range(9):
        sr.backup(tmp_path / "b.sqlite", tmp_path / "copies", now=T0 + timedelta(days=d))
    names = sorted(p.name for p in (tmp_path / "copies").iterdir())
    assert len(names) == 8 and "mine.sqlite" in names and names[-1].startswith("mountain-20270102")
    assert sqlite3.connect(tmp_path / "copies" / names[-1]).execute("PRAGMA user_version").fetchone()[0] == len(db.MIGRATIONS)


def test_a_quiet_source_is_noticed_although_its_runs_say_ok(tmp_path):
    c = db.connect(tmp_path / "h.sqlite")
    got = {h.job: h for h in jb.health(c, T0)}
    assert got["min"].quiet and got["min"].why == "nothing stored yet"
    c.execute("INSERT INTO hrdps_grids VALUES ('2026-12-24T00:00:00Z', 1, 'x', 'x', 1, 1, 'x', 'x')")
    assert {h.job: h for h in jb.health(c, T0)}["hrdps-grid"].quiet
    assert not {h.job: h for h in jb.health(c, T0 - timedelta(hours=10))}["hrdps-grid"].quiet


def test_every_job_is_a_real_command():
    parser = cli.build_parser()
    for j in jb.JOBS:
        assert parser.parse_args(jb.command(j, T0)).func
        assert all(n in {x.name for x in jb.JOBS} for n in j.then)


def test_swap_never_leaves_the_site_missing(tmp_path):
    live, new = tmp_path / "site", tmp_path / "site.new"
    for d, t in ((live, "old"), (new, "new")):
        d.mkdir()
        (d / "index.html").write_text(t)
    pub.swap(new, live)
    assert (live / "index.html").read_text() == "new" and not new.exists() and not (tmp_path / "site.old").exists()
    with pytest.raises(OSError):
        pub.swap(tmp_path / "missing", live)
    assert (live / "index.html").read_text() == "new"


def test_the_windows_task_is_hidden_and_without_admin_rights(tmp_path):
    from xml.etree import ElementTree as ET

    x = autostart.task_xml("PC\\a&b", tmp_path / "pythonw.exe", tmp_path)
    ET.fromstring(x.split("?>", 1)[1])
    assert "pythonw.exe" in x and "LeastPrivilege" in x and "IgnoreNew" in x and "a&amp;b" in x
