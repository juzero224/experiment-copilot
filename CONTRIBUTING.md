# Contributing

Thanks for helping. This project is small on purpose; please read the rules below
before you change anything.

## Setup

```bash
git clone https://github.com/juzero224/experiment-copilot.git
cd experiment-copilot
uv sync
```

## Checks

Run all three before you open a pull request. CI runs the same on Ubuntu and Windows.

```bash
uv run pytest
uv run ruff check
uv run ruff format --check
```

The default test run needs no network: the LLM is replaced by a scripted fake
(`tests/fakes.py`). Tests marked `llm` call the real API; run them only when you change
prompts or the client, with `OPENAI_API_KEY` set:

```bash
uv run pytest -m llm -s
```

## Rules that matter most

1. **Code computes, the LLM talks.** Sample sizes, tests, intervals and every judgment
   are Python. The LLM may ask, suggest and explain; it may not produce a number that
   ends up in a design or a judgment, and its interpretation contains no digits.
2. **Never overclaim.** A result that is not significant is never "no effect" or "safe".
   Nothing is shown as checked unless the data checked it; user statements stay
   statements.
3. **Every statistical function has reference-value tests and a cross-check or a
   simulation.** Do not loosen a tolerance or change an expected value to match new
   output.
4. **Decide first, then code.** New dependencies, CLI options, agent tools, defaults,
   thresholds and judgment rules go into `docs/IMPLEMENTATION_PLAN.md` first. Defaults
   and thresholds live only in its constants table and `config.py`.
5. **Build only what the current task needs.** No speculative abstractions or plugin
   layers. Ideas outside the v0.1 scope go to section 16 of the plan.

The full list is in [CLAUDE.md](CLAUDE.md); the scope is in
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md).

## Snapshot files

Some outputs are compared with reviewed files. After an intended change:

- Reports: `UPDATE_GOLDEN=1 uv run pytest tests/test_report_design.py tests/test_report_analysis.py`
  (PowerShell: `$env:UPDATE_GOLDEN = "1"` first), then review the diff of `tests/golden/`.
- Examples: `uv run python examples/generate.py`, then review the diff of `examples/`.

Commit the regenerated files together with the change that caused them.

## Pull requests

- One topic per pull request, with tests.
- Update `docs/IMPLEMENTATION_PLAN.md` in the same change when you change behavior,
  and add a line to `CHANGELOG.md`.
- Code, CLI messages and reports are in English; the project documents are in Korean.
