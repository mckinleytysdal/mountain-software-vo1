"""Optional Windows Studio queue client. Only a fixed job ID and control words leave this process."""
from __future__ import annotations

import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path


class Batch:
    def __init__(self, process=None):
        self.process = process
        self.failed = False
        self.next_check = 0.0

    def request(self, message, expected):
        proc = self.process
        proc.stdin.write(message + "\n")
        proc.stdin.flush()
        while True:
            line = proc.stdout.readline(256).strip()
            if line == expected:
                return
            if not line.startswith("wait "):
                raise RuntimeError("Studio queue disconnected. Batch interrupted.")
            print("Studio queue:", line, file=sys.stderr, flush=True)

    def check(self, *, force=False):
        if self.process and (force or time.monotonic() >= self.next_check):
            self.request("check", "ready")
            self.next_check = time.monotonic() + 1


@contextmanager
def batch(name):
    home = Path.home()
    script = home / "AI BRAIN" / "scripts" / "project_queue.py"
    if sys.platform != "win32" or not script.is_file():
        yield Batch()
        return
    python = home / "AI Brain Desktop" / "Studio" / ".venv" / "Scripts" / "python.exe"
    with subprocess.Popen(
        [str(python), "-I", "-B", str(script), "serve", name],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="ascii",
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as proc:
        job = Batch(proc)
        job.check()
        try:
            yield job
        except BaseException as exc:
            if proc.poll() is None:
                try:
                    job.request("paused" if isinstance(exc, KeyboardInterrupt) else "failed", "released")
                except (OSError, RuntimeError):
                    pass
            raise
        else:
            job.request("failed" if job.failed else "done", "released")
