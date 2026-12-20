# P6-03: Fact extraction with a local model

Status: see `tasks/backlog.md` · Size: M · Depends on: P6-05

## Goal

Find wind facts the phrase rules miss ("blown bare to rocks", "fat pillows under the
cornice") with a language model running in LM Studio on this PC, keep only facts whose quote is
in the text, and measure how often each method is right on a hand-checked sample (D76, D84).

## Context (read before starting)

- D76: rules first, local model second; precision measured per method on a hand-checked sample.
- D80: Explor8ion's text never goes to a language model. D83: captures may.
- The registry's `ai_extraction` flag decides which web sources may be read.

## Steps

1. Migration 20: `llm_reads` (every read: status, counts, seconds; keyed by text hash, model and
   prompt version) and `llm_facts` (label, quote, aspect, place, peak).
2. `extract/llm.py`: localhost-only client; a fixed prompt with JSON-schema output; the text sent
   between markers as data; quote check against the text; peak from the quote, the place, the
   picked peak, or the title; rerun skips what was read.
3. `extract/evaluate.py`: a seeded sample per method into a CSV for marking, precision with a
   Wilson 95 % interval, and a rules-versus-model comparison on the same texts.
4. `mountain extract llm/facts/compare/sample/precision`.

## Acceptance criteria

- [ ] Offline tests (fake model): non-local address refused; made-up quotes dropped; Explor8ion
      never read; failures logged and retried; rerun without duplicates; sample, precision,
      compare; migration 20; CLI.
- [ ] A live run with `openai/gpt-oss-20b` reads the cached MCR reports.
- [ ] `uv run pytest -q` passes; wording test passes.

## Verify

```powershell
uv run pytest -q tests/test_extract_llm.py
uv run mountain extract llm --kind web_report
uv run mountain extract facts
uv run mountain extract compare
uv run mountain extract sample --n 30
uv run pytest -q
```

## Needs McKinley

Mark `data/processed/extract_check.csv` (y or n per fact), then `mountain extract precision`.
Until then the model's facts are unreviewed proposals and are not used as labels.

## Not in scope

Screenshots (vision model), embeddings, using model facts as labels without review, and recall.
