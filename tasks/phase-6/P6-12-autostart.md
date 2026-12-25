# P6-12: Start with Windows

Status: see `tasks/backlog.md` · Size: S · Depends on: P6-11, after its 24 h run

## Goal

McKinley approved this on 2026-12-24 for when the service is built and tested: it starts at log-in,
hidden, and restarts after a crash. `mountain service on` and `mountain service off`.

## Acceptance criteria

- [ ] No window at log-in or during runs. Stops cleanly at shutdown.
- [ ] `off` removes the task completely; `status` says whether it is on.
- [ ] Set up and checked from McKinley's own terminal: a tool started by the Claude app writes AppData
      and registry changes to a private copy.

## Needs McKinley

One click if Windows asks for administrator rights.
