# Experiment Copilot

A local command-line agent that helps people with little A/B testing experience design
statistically sound experiments. You describe the change in your own words; the agent
asks for what it needs and writes a design document you can run the experiment from.

> **Status: v0.1 in development.** Experiment design works today. Result analysis
> (`expcopilot analyze`) is still being built and is not available yet.

## How it works

- **The LLM talks, Python computes.** The model turns your request into a hypothesis,
  proposes metrics and asks questions. Sample sizes, durations and design checks are
  calculated by Python code, never by the model.
- **Every number comes from you.** The model can only record a number if it quotes your
  own message that states it. Numbers it guesses or invents are rejected.
- **You confirm the design.** Nothing is marked as designed until you say yes in the
  terminal.
- **Files, not a service.** Each experiment is a folder with `spec.json` (the design as
  data), `design.md` (the design document) and `conversation.md` (the conversation).

## Requirements

- [uv](https://docs.astral.sh/uv/) (it installs Python 3.11 for you if needed)
- An OpenAI API key, only for the `design` conversation. Everything else works without
  one.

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

## Configuration

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Needed for `design`. Read by the OpenAI SDK. |
| `EXPCOPILOT_MODEL` | Model to use (default `gpt-6-luna`). It must support tool calling in the Chat Completions API. `--model` overrides it for one run. |
| `OPENAI_BASE_URL` | An OpenAI-compatible endpoint. Best effort; not officially supported. |

OpenAI bills API usage separately from ChatGPT subscriptions. The design conversation
sends only the text of the conversation and the design to the API.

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
