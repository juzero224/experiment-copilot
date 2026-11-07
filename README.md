# Experiment Copilot

A local command-line agent that helps people with little A/B testing experience design
statistically sound experiments and read their results correctly. You describe the
change in your own words; the agent asks for what it needs and writes a design document
you can run the experiment from. Afterwards, `analyze` checks the data and tells you
what the result does and does not support.

> **Status: v0.1 in development.** Design and analysis both work. Release preparation
> (examples, more documentation) is still in progress.

## How it works

- **The LLM talks, Python computes.** The model turns your request into a hypothesis,
  proposes metrics and asks questions. Sample sizes, durations and design checks are
  calculated by Python code, never by the model.
- **Every number comes from you.** The model can only record a number if it quotes your
  own message that states it. Numbers it guesses or invents are rejected.
- **You confirm the design.** Nothing is marked as designed until you say yes in the
  terminal.
- **Rules decide, not the AI.** The analysis keeps three things apart: what the data
  shows, whether the experiment can be trusted, and what that means for the decision.
  Fixed rules in code set all three; an optional AI interpretation can explain them but
  never change them, and it contains no numbers.
- **Files, not a service.** Each experiment is a folder with `spec.json` (the design as
  data), `design.md` (the design document), `conversation.md` (the conversation), and
  after analysis `analysis.json` and `report.md`.

## Requirements

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 for you if needed)
- An OpenAI API key, only for the `design` conversation and the optional AI
  interpretation in `analyze`. Everything else works without one.

## Install

```bash
git clone https://github.com/juzero224/experiment-copilot.git
cd experiment-copilot
uv sync
```

Run commands with `uv run expcopilot ...` from the project folder.

## Quick start

### 1. Calculate a sample size (no API key needed)

```bash
uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000
```

With a 10% conversion rate, to detect a relative +10% change (10% -> 11%) with 2,000 new
users a day, you need 14,749 users per group: 15 days, 21 days recommended (whole weeks).
Add `--table` to compare several effect sizes, or `--json` for machine-readable output.

### 2. Design an experiment in conversation

Set your OpenAI API key once:

```bash
# macOS / Linux
export OPENAI_API_KEY="sk-..."
```

```powershell
# Windows PowerShell (applies to terminals you open afterwards)
setx OPENAI_API_KEY "sk-..."
```

Then describe what you want to test, in any language:

```bash
uv run expcopilot design "Will a new signup button design raise the signup rate?"
```

The agent will ask for the current conversion rate, the smallest change worth detecting
(relative or absolute) and how many new users arrive per day. When the design is
complete it shows a summary, with the words each number came from, and asks you to
confirm.

- Type `/show` to see the design so far, or `/quit` to save a draft and stop.
- The design is saved to `experiments/<date>-<name>/` (`spec.json` and `design.md`) after
  every change, so nothing is lost if you stop.
- The conversation is added to `conversation.md` in the same folder, so you keep a record
  of what was said. It stays on your computer and includes everything you typed.
- Continue a draft later: `uv run expcopilot design --spec experiments/<folder>/spec.json`

**Choosing a model.** The default, `gpt-6-luna`, is fast and costs about a cent per
conversation, but it sometimes slips words from another language into its replies or
asks an incomplete question. `gpt-6-sol` was steadier in our tests and costs roughly
10-20 cents per conversation. Pick it for one run with `--model gpt-6-sol`, or for every
run with `EXPCOPILOT_MODEL=gpt-6-sol`. Either way, numbers are checked against your own
words, so a model slip cannot put an invented number into the design.

### 3. Check or confirm a design (no API key needed)

```bash
uv run expcopilot validate experiments/<folder>/spec.json
uv run expcopilot validate experiments/<folder>/spec.json --confirm
```

`validate` lists problems and recomputes the plan without changing files. `--confirm`
marks a design without errors as confirmed and saves `spec.json` and `design.md`. You can
also write `spec.json` by hand and confirm it this way, without an API key.

### 4. Analyze the results

Export one row per user, with the variant and a 0/1 (or true/false) column for each
metric named in the design:

```csv
user_id,variant,signup,had_error
u00001,A,0,0
u00002,B,1,0
```

```bash
uv run expcopilot analyze results.csv --spec experiments/<folder>/spec.json
```

- The data is checked first: missing values, unknown variants, non-0/1 values, users
  repeated in a group, and users in both groups each stop the analysis. Nothing is
  guessed or dropped; fix the source data and run again.
- You are then asked four questions the data cannot answer (did it run for the planned
  time, did anyone stop it early, did anything change, are the metrics defined as
  designed). Answer `y`, `n` or `?`. Answers are recorded as your statements.
- `analysis.json` and `report.md` are saved next to the spec. The report gives the
  results, which checks passed, which items could not be checked, and one of four
  decision guidances: candidate for launch review, no evidence of improvement, launch
  not recommended, or on hold.
- `--no-llm` skips the AI interpretation; `--no-input` records every question as "don't
  know" (the decision is then on hold). CSV files saved by Korean Excel (CP949) are read
  too. Aggregated input (one row per group) is not supported yet.

## Configuration

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Needed for `design` and the AI interpretation in `analyze`. Read by the OpenAI SDK. |
| `EXPCOPILOT_MODEL` | Model to use (default `gpt-6-luna`). It must support tool calling in the Chat Completions API. `--model` overrides it for one run. |
| `OPENAI_BASE_URL` | An OpenAI-compatible endpoint. Best effort; not officially supported. |

OpenAI bills API usage separately from ChatGPT subscriptions. The design conversation
sends only the text of the conversation and the design. The AI interpretation sends only
the design and aggregate results (counts per group); user ids and raw rows never leave
your computer.

## Scope of v0.1

- Two groups (A/B), users randomly assigned, one row per user.
- A primary metric that is 0/1 per user, such as "signed up".
- Two-sided test with a fixed sample size, analyzed once after the planned size and
  duration are reached.
- Not supported: revenue or other averages, A/B/n tests, sequential or Bayesian
  testing, one-sided tests, segment analysis.

## Development

```bash
uv run pytest
uv run ruff check
uv run ruff format --check
```

Tests run without a network. Tests marked `llm` call the real API and are skipped by
default; run them with `uv run pytest -m llm` when `OPENAI_API_KEY` is set (each run
costs a little).

Project documents: [docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) (goals and
scope) and [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) (design and
roadmap).

## License

[MIT](LICENSE)
