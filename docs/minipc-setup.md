# Running the daily collection (not switched on)

**The schedule is off.** No code in this repository creates a scheduled task or timer.
Nothing runs on its own until McKinley follows one of the two recipes below and turns it on:
Windows Task Scheduler on the Windows PC (section A), or a systemd timer on the Mini PC
(section B). Which one, and when, is McKinley's call (`docs/needs-from-mckinley.md`, item 9).

One command does the whole round: `uv run mountain daily`. It runs every collector in order
(today: weather; Avalanche Canada forecasts, MIN reports and stations join as Phase 2 builds
them), each guarded so one failing source does not stop the others. Each step writes one row
to `source_runs`, so `uv run mountain status` shows the last run of every source. The exit
code is 0 only when every step was `ok`. `uv run mountain daily --dry-run` lists the steps
without running them.

## Setup (either machine)

1. Install `uv`, clone this repo, then run:

   ```bash
   uv sync
   uv run pytest
   ```
2. Put the GPX files in place (see `docs/needs-from-mckinley.md`), then run:

   ```bash
   uv run mountain routes load
   uv run mountain weather cells
   uv run mountain weather backfill
   ```
3. Try one round by hand:

   ```bash
   uv run mountain daily --dry-run
   uv run mountain daily
   uv run mountain status
   ```

   The weather step finds cells for any new route or summit-grid points (no API calls when
   there are none), then stores the newest published HRDPS run for every cell. Running it
   twice adds no rows and makes no extra forecast calls.

Run it about every 6 hours: HRDPS runs at 00, 06, 12 and 18 UTC and is published 1 to 3 h
later. 20 minutes past 03, 09, 15 and 21 UTC catches each run; if a run is not out yet, the
collector steps back to the previous one.

## A. Windows PC: Task Scheduler (off)

`scripts/daily.ps1` changes to the repository folder, runs `uv run mountain daily` and
appends everything to `data/logs/daily.log` (git-ignored). Its exit code is the command's.
Check it by hand first:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\daily.ps1 -DryRun
Get-Content data\logs\daily.log -Tail 20
```

To turn the schedule on (McKinley only), in PowerShell, with the repository path filled in:

```powershell
schtasks /Create /TN "Mountain Software daily" /SC HOURLY /MO 6 /ST 20:20 /TR "powershell -NoProfile -ExecutionPolicy Bypass -File C:\path\to\mountain-software-vo1\scripts\daily.ps1"
```

20:20 Mountain Standard Time is 03:20 UTC, so the task runs at 03:20, 09:20, 15:20 and 21:20
UTC in winter (an hour earlier in UTC during daylight time, still after each run is
published). It runs only while McKinley is logged on and the PC is awake; "run whether the
user is logged on or not" needs his password in the Task Scheduler window.

Pause, check or remove it:

```powershell
schtasks /Change /TN "Mountain Software daily" /DISABLE
schtasks /Query /TN "Mountain Software daily" /V /FO LIST
schtasks /Delete /TN "Mountain Software daily" /F
```

## B. Mini PC (Linux): systemd timer (off)

`~/.config/systemd/user/mountain-daily.service`

```ini
[Unit]
Description=Mountain Software: daily collection round

[Service]
Type=oneshot
WorkingDirectory=%h/mountain-software-vo1
ExecStart=/bin/sh -c 'mkdir -p data/logs && %h/.local/bin/uv run mountain daily >> data/logs/daily.log 2>&1'
```

`~/.config/systemd/user/mountain-daily.timer`

```ini
[Unit]
Description=Run the collection round 4 times a day

[Timer]
OnCalendar=*-*-* 03,09,15,21:20:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
```

Turn it on only when ready:

```bash
systemctl --user enable --now mountain-daily.timer
```

## Backups

Back up `data/processed/mountain.sqlite` and `data/raw/`. Neither is in git.

Notes:
- Free Open-Meteo use is non-commercial, with limits of 10,000 calls a day
  and 5,000 an hour. Four runs a day for about 15 cells is about 60 calls a day.
- If a run is missed, `weather backfill --start <date>` fills it from the
  archive later, with true issue times for dates from 2026-04-02 on.
