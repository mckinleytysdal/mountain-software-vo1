# P6-17: One-click save button for posts

**Goal.** McKinley saves a post he is reading in Brave with one click, instead of copying it into a form.

**Files.** `extension/capture-button/`, `src/mountain_software/capture.py` (`import_inbox`),
`cli.py` (`capture import`), `service/jobs.py`, `tests/test_capture.py`.

**Acceptance.**
- One selection and one click give one file; the service stores it with its link and facts.
- The extension has no standing access to any website and does nothing without a click.
- The same post twice is one capture, and dates or a peak added by hand are kept.
- Tracking codes are removed from links. Text from sites that forbid language models is refused.

**Verify.** `uv run pytest -q tests/test_capture.py`; load the extension and save one post.
