"""The loop: start what is due, watch it, write down how it went.

Every job is its own process without a window and below normal priority. One that crashes or hangs
is written down and tried again later; the others do not notice. ``service_jobs`` remembers when
each job is due, so after sleep or a restart an overdue job runs once and then keeps its rhythm.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .. import db
from ..web import cadence
from .jobs import JOBS, Job, command, next_due

LOG_DIR = Path("data/logs")
BACKUP_DIR = Path.home() / ".mountain-software" / "backups"
MAX_PARALLEL = 6
MAX_LOG_BYTES = 2_000_000
STORM_CHECK = timedelta(minutes=30)


def _stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class AlreadyRunning(RuntimeError):
    pass


class Lock:
    """One service at a time. The system frees the lock when the process ends, also after a crash."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.file = path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self.file.seek(0)
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.file.close()
            raise AlreadyRunning("the service is already running") from exc

    def close(self) -> None:
        if os.name == "nt":
            import msvcrt

            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        self.file.close()


def is_running(log_dir: Path = LOG_DIR) -> bool:
    try:
        Lock(log_dir / "service.lock").close()
    except AlreadyRunning:
        return True
    return False


def rotate(path: Path, limit: int = MAX_LOG_BYTES) -> None:
    if path.is_file() and path.stat().st_size > limit:
        path.replace(path.with_suffix(".old.log"))


@dataclass
class Running:
    job: Job
    started: datetime
    deadline: datetime
    process: subprocess.Popen
    log: Path


def spawn(job: Job, now: datetime, db_path: Path, log_dir: Path) -> Running:
    log = log_dir / "jobs" / f"{job.name}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    rotate(log)
    args = [sys.executable, "-m", "mountain_software.cli", "--db", str(db_path), *command(job, now)]
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if os.name == "nt" else 0
    with log.open("ab") as out:
        out.write(f"==== {_stamp(now)} {' '.join(args[3:])}\n".encode())
        out.flush()
        p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=flags,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
    return Running(job, now, now + timedelta(minutes=job.timeout_min), p, log)


def stop_tree(p: subprocess.Popen) -> None:
    """End a job and the helpers it started."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True, check=False,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        p.kill()
    try:
        p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        pass


def last_line(log: Path) -> str:
    try:
        lines = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines()[-30:] if x.strip()]
    except OSError:
        return ""
    return lines[-1][:300] if lines and not lines[-1].startswith("====") else ""


class Service:
    def __init__(self, db_path: Path, *, jobs: tuple[Job, ...] = JOBS, log_dir: Path = LOG_DIR,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC), start=None, storm=None):
        self.db_path, self.jobs, self.log_dir, self.clock = Path(db_path), jobs, log_dir, clock
        self.start = start or (lambda job, now: spawn(job, now, self.db_path, self.log_dir))
        self.storm_check = storm or (lambda conn, now: cadence.cadence(conn, now).storm)
        self.running: dict[str, Running] = {}
        self.storm = False
        self.storm_due = datetime.min.replace(tzinfo=UTC)
        self.conn = db.connect(self.db_path)
        now = _stamp(clock())
        with self.conn:
            self.conn.executemany("INSERT OR IGNORE INTO service_jobs (job, next_due_utc) VALUES (?, ?)",
                                  [(j.name, now) for j in jobs])

    def log(self, text: str) -> None:
        path = self.log_dir / "service.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        rotate(path)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{_stamp(self.clock())} {text}\n")

    def _finish(self, r: Running, code: int, message: str) -> None:
        now, ok = self.clock(), code == 0
        row = self.conn.execute("SELECT failures FROM service_jobs WHERE job = ?", (r.job.name,)).fetchone()
        failures = 0 if ok else row[0] + 1
        due = next_due(r.job, now, ok, failures, self.storm)
        with self.conn:
            self.conn.execute(
                """UPDATE service_jobs SET next_due_utc = ?, last_finish_utc = ?, last_exit = ?, failures = ?,
                       last_message = ?, last_ok_utc = CASE WHEN ? THEN ? ELSE last_ok_utc END WHERE job = ?""",
                (_stamp(due), _stamp(now), code, failures, message, ok, _stamp(now), r.job.name))
            if ok:
                for name in r.job.then:
                    self.conn.execute("UPDATE service_jobs SET next_due_utc = MIN(next_due_utc, ?) WHERE job = ?",
                                      (_stamp(now), name))
        took = (now - r.started).total_seconds()
        self.log(f"{r.job.name}: {'ok' if ok else f'exit {code}'} after {took:.0f} s, next {_stamp(due)}"
                 + ("" if ok else f" ({message})"))

    def tick(self) -> None:
        """One look at everything. Never raises for a job's sake."""
        now = self.clock()
        for name, r in list(self.running.items()):
            code = r.process.poll()
            if code is None and now < r.deadline:
                continue
            del self.running[name]
            if code is None:
                stop_tree(r.process)
                self._finish(r, 124, f"stopped after {r.job.timeout_min:.0f} minutes without finishing")
            else:
                self._finish(r, code, last_line(r.log))
        if now >= self.storm_due:
            self.storm_due = now + STORM_CHECK
            try:
                self.storm = bool(self.storm_check(self.conn, now))
            except sqlite3.Error as exc:
                self.log(f"storm check failed, keeping {'storm' if self.storm else 'calm'} rhythm: {exc}")
        due = {r["job"]: _parse(r["next_due_utc"]) for r in self.conn.execute("SELECT job, next_due_utc FROM service_jobs")}
        lanes = {r.job.lane for r in self.running.values()}
        for job in sorted(self.jobs, key=lambda j: due[j.name]):
            if len(self.running) >= MAX_PARALLEL:
                break
            if job.name in self.running or job.lane in lanes or due[job.name] > now:
                continue
            with self.conn:
                self.conn.execute("UPDATE service_jobs SET last_start_utc = ? WHERE job = ?", (_stamp(now), job.name))
            try:
                self.running[job.name] = self.start(job, now)
                lanes.add(job.lane)
            except OSError as exc:
                self._finish(Running(job, now, now, None, Path()), 125, f"could not start: {exc}")
        self.heartbeat(now)

    def heartbeat(self, now: datetime) -> None:
        self.log_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.log_dir / "service.json.tmp"
        tmp.write_text(json.dumps({"alive_utc": _stamp(now), "pid": os.getpid(), "storm": self.storm,
                                   "running": sorted(self.running)}), encoding="utf-8")
        try:
            tmp.replace(self.log_dir / "service.json")
        except OSError:
            pass  # a reader has it open on Windows; the next beat is seconds away

    def close(self) -> None:
        for r in self.running.values():
            stop_tree(r.process)
            with self.conn:  # it did not fail: run it again at the next start
                self.conn.execute("UPDATE service_jobs SET last_message = 'interrupted by stop' WHERE job = ?", (r.job.name,))
        self.running.clear()
        self.conn.close()


def run_forever(db_path: Path, *, log_dir: Path = LOG_DIR, minutes: float | None = None, pause_s: float = 5.0) -> None:
    lock = Lock(log_dir / "service.lock")
    stop = log_dir / "service.stop"
    stop.unlink(missing_ok=True)
    service = Service(db_path, log_dir=log_dir)
    end = time.monotonic() + minutes * 60 if minutes else None
    service.log(f"started, pid {os.getpid()}")
    try:
        while not stop.exists() and (end is None or time.monotonic() < end):
            try:
                service.tick()
            except sqlite3.OperationalError as exc:  # a locked database: look again in a moment
                service.log(f"database busy: {exc}")
            time.sleep(pause_s)
    finally:
        service.close()
        service.log("stopped")
        stop.unlink(missing_ok=True)
        lock.close()


def request_stop(log_dir: Path = LOG_DIR, wait_s: float = 60) -> bool:
    """Ask the running service to end. True when it has (or none was running)."""
    if not is_running(log_dir):
        return True
    (log_dir / "service.stop").write_text("stop", encoding="ascii")
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if not is_running(log_dir):
            return True
        time.sleep(1)
    return False


def backup(db_path: Path, folder: Path = BACKUP_DIR, keep: int = 7, now: datetime | None = None) -> Path:
    """A consistent copy of the database while others use it. Keeps the newest ``keep`` of its own copies."""
    now = now or datetime.now(UTC)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"mountain-{now:%Y%m%dT%H%M%SZ}.sqlite"
    tmp = out.with_suffix(".tmp")
    src, dst = sqlite3.connect(db_path), sqlite3.connect(tmp)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("the copy did not pass its check")
    finally:
        src.close()
        dst.close()
    tmp.replace(out)
    for old in sorted(folder.glob("mountain-*Z.sqlite"))[:-keep]:
        old.unlink()
    return out
