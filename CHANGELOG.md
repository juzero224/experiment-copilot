# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-11-07

First release.

### Added

- `expcopilot sample-size`: sample size and duration for a two-sided two-proportion
  z-test, with an MDE trade-off table (`--table`) and JSON output.
- `expcopilot design`: design an experiment in conversation with an LLM. Numbers are
  recorded only with a quote of the user's own words; the design is saved after every
  change, can be resumed with `--spec`, and the conversation is kept in
  `conversation.md`.
- `expcopilot validate`: design checks D001–D015 and `--confirm` to confirm a design,
  also for hand-written specs.
- `expcopilot analyze`: data quality checks Q01–Q07 (including users in both groups),
  sample ratio mismatch, a z-test with difference and relative-lift intervals, the four
  fixed questions, and three-layer judgment (statistical result, experiment validity,
  decision guidance) written to `analysis.json` and `report.md`.
- Optional AI interpretation of the analysis, kept only if it matches the decision and
  contains no numbers; `--no-llm` and `--no-input` for offline and scripted runs.
- `design.md` and `report.md` documents, and examples for six scenarios in `examples/`.

### Not included

- Aggregated input (one row per group), averages and ratio metrics, A/B/n, sequential
  or Bayesian testing, and the other items under "Limitations of v0.1" in the README.
