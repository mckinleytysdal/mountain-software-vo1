"""Phase 6 fact extraction beyond the phrase rules (P6-03, D84).

- ``llm``: a local language model (LM Studio, on this PC only) proposes wind facts; every quote
  is checked against the text, so a fact the text does not say is dropped.
- ``evaluate``: a hand-check sample per method (rules, local model) and precision with a
  95 % interval from McKinley's marks.
"""
