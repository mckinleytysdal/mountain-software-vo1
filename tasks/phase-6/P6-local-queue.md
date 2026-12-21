# Local batch queue

Owner request, 2026-12-21. Use the installed desktop scheduler for the daily collector
and local model extraction, weather backfill and terrain batches. Leave the timer, standalone installations, dry runs, data
contracts and model choices unchanged. Check admission between sources and model inputs.
No project content crosses the process boundary.

Verify with `uv run mountain daily --dry-run`, `uv run pytest -q tests/test_daily.py tests/test_extract_llm.py tests/test_repo_hygiene.py` and `uv run pytest -q`.
Use fixtures for all model and collector tests.
