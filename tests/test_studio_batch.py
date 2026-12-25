"""Exercise the desktop hook with an in-process substitute only."""
from contextlib import contextmanager
from types import SimpleNamespace
import sys

import pytest
from mountain_software import cli


@pytest.mark.parametrize("command,group,entry,job_id", [
    (["daily"], cli.service, "cmd_daily", "mountain-daily"),
    (["extract", "llm"], cli.reports, "cmd_extract_llm", "mountain-extract"),
    (["weather", "backfill"], cli.weather, "cmd_weather_backfill", "mountain-backfill"),
    (["terrain", "compute"], cli.ground, "cmd_terrain_compute", "mountain-terrain"),
])
def test_batch_commands(monkeypatch, command, group, entry, job_id):
    events = []

    @contextmanager
    def stub(name):
        events.append(name)
        slot = SimpleNamespace(check=lambda force: events.append(force), failed=False)
        yield slot
        events.append(slot.failed)

    def process(args):
        args.batch_check()
        return 1

    monkeypatch.setattr(cli, "batch", stub)
    monkeypatch.setattr(group, entry, process)
    monkeypatch.setattr(sys, "argv", ["mountain", *command])
    assert cli.main() == 1
    assert events == [job_id, True, True]


def test_dry_run_needs_no_slot(monkeypatch):
    monkeypatch.setattr(cli, "batch", lambda _: pytest.fail("unexpected batch"))
    monkeypatch.setattr(sys, "argv", ["mountain", "daily", "--dry-run"])
    assert cli.main() == 0
