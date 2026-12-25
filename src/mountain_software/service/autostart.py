"""Start the service with Windows: one Task Scheduler task at log-in, for this user, without a window (P6-12)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

TASK = "MountainSoftwareService"
ROOT = Path(__file__).resolve().parents[3]


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def task_xml(user: str, pythonw: Path, root: Path = ROOT) -> str:
    """At log-in, normal rights, one copy, again every 10 minutes if it ended (a second copy ends at once)."""
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Mountain Software: keeps weather, reports and images fresh. Remove with: mountain service off</Description></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>{escape(user)}</UserId><Delay>PT1M</Delay>
      <Repetition><Interval>PT10M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition></LogonTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit><Priority>7</Priority><Hidden>false</Hidden><Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(str(pythonw))}</Command>
    <Arguments>-m mountain_software.cli service run</Arguments><WorkingDirectory>{escape(str(root))}</WorkingDirectory></Exec></Actions>
</Task>"""


def _user() -> str:
    return f"{os.environ.get('USERDOMAIN', '.')}\\{os.environ.get('USERNAME', '')}"


def describe() -> str:
    if os.name != "nt":
        return "only on Windows"
    return "yes" if _schtasks("/Query", "/TN", TASK).returncode == 0 else "no"


def on(root: Path = ROOT) -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if os.name != "nt" or not pythonw.is_file():
        raise RuntimeError("needs Windows and pythonw.exe beside this Python")
    xml = root / "data" / "logs" / "autostart.xml"
    xml.parent.mkdir(parents=True, exist_ok=True)
    xml.write_text(task_xml(_user(), pythonw, root), encoding="utf-16")
    made = _schtasks("/Create", "/TN", TASK, "/XML", str(xml), "/F")
    if made.returncode:
        raise RuntimeError(f"Windows refused the task: {made.stderr.strip() or made.stdout.strip()}")
    started = _schtasks("/Run", "/TN", TASK)
    return f"on: task {TASK} starts it at log-in" + ("; started now" if started.returncode == 0 else f"; not started: {started.stderr.strip()}")


def off() -> str:
    if describe() != "yes":
        return "off: there was no task"
    gone = _schtasks("/Delete", "/TN", TASK, "/F")
    if gone.returncode:
        raise RuntimeError(f"Windows refused: {gone.stderr.strip()}")
    return f"off: task {TASK} removed"
