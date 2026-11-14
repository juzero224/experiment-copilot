# Experiment Copilot

A local command-line agent that helps people with little A/B testing experience design
statistically sound experiments and read their results correctly. You describe the
change in your own words; the agent asks for what it needs and writes a design document
you can run the experiment from. Afterwards, `analyze` checks the data and tells you
what the result does and does not support.

[한국어 README](README.ko.md) · Write your request in Korean and every document and
message about that experiment comes out in Korean.

## How it works

- **The LLM talks, Python computes.** The model turns your request into a hypothesis,
  proposes metrics and asks questions. Sample sizes, tests, intervals and every judgment
  are calculated by Python code, never by the model.
- **Every number comes from you.** The model can only record a number if it quotes your
  own message that states it. Numbers it guesses or invents are rejected.
- **You make the decisions.** Nothing is marked as designed until you confirm it, and
  the analysis gives decision guidance, never an order to launch.
- **Rules decide, not the AI.** The analysis keeps three things apart: what the data
  shows, whether the experiment can be trusted, and what that means for the decision.
  Fixed rules set all three; an optional AI interpretation can explain them but never
  change them, and it contains no numbers.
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

## Quick start (no API key needed)

Analyze one of the bundled examples:

```bash
uv run expcopilot analyze examples/signup/data/improvement.csv --spec examples/signup/spec.json --no-llm --out my-first-report
```

Answer the four questions with `y`, then open `my-first-report/report.md`. See
[examples/README.md](examples/README.md) for the other scenarios (no effect, too small a
sample, a broken split, users in both groups, a guardrail that got worse).

## Step by step

### 1. Calculate a sample size

```bash
uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000
```

With a 10% conversion rate, to detect a relative +10% change (10% -> 11%) with 2,000 new
users a day, you need 14,749 users per group: 15 days, 21 days recommended (whole weeks).
Add `--table` to compare several effect sizes, or `--json` for machine-readable output.

To compare more than one new version with the current one (an A/B/n test, v0.8), give
the number of treatments, up to 4:

```bash
uv run expcopilot sample-size --baseline 0.10 --mde-rel 0.10 --daily-users 2000 --treatments 2
```

Every group then gets the same share, and each treatment is compared with the control
at 0.05 / 2 = 0.025 (Bonferroni), so each group needs 17,860 users: 53,580 in total and
28 days recommended.

For a metric that is a number per unit, such as revenue per visitor (v0.3), give its
mean and standard deviation instead of a rate:

```bash
uv run expcopilot sample-size --mean 50 --sd 100 --mde-rel 0.10 --daily-users 500
```

Most people do not know the standard deviation. Compute it, with the mean and how
skewed the values are, from data from before the experiment (one row per unit):

```bash
uv run expcopilot baseline last_month.csv --spec experiments/<folder>/spec.json
```

The code reads the file and records the numbers in the draft design with the source
"data" and the file's SHA-256; the AI never sees the file.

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

You do not need to know what to test yet. The agent interviews you in stages: what
you will decide from the result, what each group gets, who enters the experiment and
when, what is randomized (users, or for example customer accounts), how the result is
measured and within what window, the current numbers, and what could spoil the
comparison. When you are unsure it explains the options and recommends one. When the
design is complete it shows a summary, with the words each number came from, and asks
you to confirm. For example:

```bash
uv run expcopilot design "We want to call craft studios that haven't opened a class ten days after joining our platform. Should we test it first?"
```

[examples/studio_call/](examples/studio_call/) has a full conversation like this one (in
Korean) and the design it produced.

- **Numbers come from code, shown as code computed them.** Sample sizes, durations and
  the feasibility table appear under "Computed by code", not retyped by the AI, and are kept
  in `conversation.md`.
- **Say the volume the way you know it:** new eligible units per day, week or month
  ("about 13 new accounts a month"). The code works out the daily average.
- **No baseline rate yet?** From your volume the code shows the smallest change you could
  detect in each period, for several possible baselines. You learn early whether an
  experiment at this size can answer your question at all. If the rate cannot be found
  out, you can pick one you find plausible as an assumption: the design records it as your
  assumption and reminds you to compare it with the control group's rate later.
- **Something to find out first?** The agent asks whether to stop there; the code then
  lists what is still missing and how to continue.
- `design.md` starts with "How to read this design": who wrote each part and what
  checked it.
- **What to collect is part of the design.** The agent asks where the assignment and
  each metric are recorded, and `design.md` has a "Results data to collect" section:
  the records to set up before the experiment starts, the CSV columns and its first
  line, and the totals alternative.
- **How much worse may a guardrail get? (v0.5)** For each guardrail the agent asks the
  largest worsening you could accept, in percentage points or the metric's units
  ("errors must not rise more than 0.5 pp") or in % ("revenue must not fall more than
  3%"), and its current level. With a limit, the analysis checks that the guardrail
  stayed inside it (non-inferiority), and a launch candidate needs every such guardrail
  inside. With its current level too, the code sizes the experiment for that check: the
  plan is the largest sample the primary metric or any guardrail needs, and `design.md`
  lists each. The limit is set before the experiment, never after seeing results.
  `expcopilot baseline` computes a guardrail's current level from past data when its
  column is in the file.

- Type `/show` to see the design so far, or `/quit` to stop; the draft is already saved.
- Files go to `experiments/<date>-<name>/` after every change. The conversation is kept
  in `conversation.md` there, with the design exactly as shown when you were asked to
  confirm it; it stays on your computer and includes everything you typed.
- Continue a draft later: `uv run expcopilot design --spec experiments/<folder>/spec.json`

**Choosing a model.** The default, `gpt-6-luna`, is fast and costs about a cent per
conversation, but it sometimes slips words from another language into its replies or
asks an incomplete question. `gpt-6-sol` was steadier in our tests and costs roughly
10-20 cents per conversation. Pick it for one run with `--model gpt-6-sol`, or for every
run with `EXPCOPILOT_MODEL=gpt-6-sol`. Either way, numbers are checked against your own
words, so a model slip cannot put an invented number into the design.

### 3. Check or confirm a design

```bash
uv run expcopilot validate experiments/<folder>/spec.json
uv run expcopilot validate experiments/<folder>/spec.json --confirm
```

`validate` lists problems and recomputes the plan without changing files. `--confirm`
marks a design without errors as confirmed and saves `spec.json` and `design.md`.

### 4. Analyze the results

Export one row per randomized unit (a user, or the account if accounts were
randomized), with the variant and a 0/1 (or true/false) column for each metric in the
design. The id column is `user_id` by default; name another with `--user-col`, for
example `--user-col account_id`.

```csv
user_id,variant,signup,had_error
u00001,A,0,0
u00002,B,1,0
```

```bash
uv run expcopilot analyze results.csv --spec experiments/<folder>/spec.json
```

An optional `assigned_at` column, the day each unit was first assigned (`2026-11-03`, or
with a time such as `2026-11-03T09:15:00+09:00`), adds the trend over time to
`report.html` (v0.7). It is never used for the decision. If a value is empty or not a
date, nothing is guessed: the trend is left out and the report says why.

If you can only export totals, one row per variant works too: `users` is how many
were assigned to the group, and each metric column how many of them have 1. A file
with a `users` column and no id column is read as totals; `--format user` or
`--format aggregated` overrides that.

```csv
variant,users,signup,had_error
A,4000,392,46
B,4000,503,33
```

- The data is checked first: missing values, unknown variants, non-0/1 values, users
  repeated in a group, and users in both groups each stop the analysis. Nothing is
  guessed or dropped; fix the source data and run again.
- You are then asked four questions the data cannot answer (did it run for the planned
  time, did anyone stop it early, did anything change, are the metrics defined as
  designed). Answer `y`, `n` or `?`. Answers are recorded as your statements.
- Totals cannot show missing values, repeated users or users in both groups, so those
  checks are not run and a fifth question asks whether you checked them before
  totaling.
- `analysis.json` and `report.md` are saved next to the spec (or in `--out`). The report
  gives the results, which checks passed, which items could not be checked, and one of
  four decision guidances: candidate for launch review, no evidence of improvement,
  launch not recommended, or on hold. A result on hold also says where the data
  points so far ("Direction so far, not a conclusion") and what would settle it.
- **Charts (v0.6).** `report.html` is saved beside `report.md`: the same report with
  charts, one file that opens in any browser (nothing downloaded, light and dark). It shows each group's share of the planned sample, and for every metric the
  group values and the difference with its confidence interval against 0, the primary
  metric's MDE and a guardrail's acceptable worsening. Charts of results before the plan
  say they are for reference. The local screen shows the same charts.
- **Look at the data (v0.7).** With one row per unit, `report.html` adds a section after
  the results, for reference only: each continuous metric's values (and a ratio metric's
  numerator and denominator) by group as histograms with quantiles, and with an
  `assigned_at` column, new units per day, the treatment share, and each metric's
  values and difference with its interval so far. Each day is the units assigned by then,
  measured at this analysis; the report says the daily intervals are not a basis for
  decisions, since looking every day makes false positives more likely. A small script
  inside the file adds tooltips, sortable tables and buttons to show one metric; without
  it every number is still there. None of this is sent to the AI.
- **Every analysis is kept (v0.5).** Each run also saves its `analysis.json` and
  `report.md` (and `report.html`) under `analyses/<time>/` next to the spec. When results were looked at
  before the planned sample or duration, the question about stopping early says how
  often, and the report's "Analysis history" lists the earlier analyses. It also gives
  the false positive rate of looking more than once: the chance of a "significant"
  result when the change has no effect, if you stop at the first look that is
  significant (for example about 8% instead of 5% for a look at 61% of the planned
  sample and one at 100%). The record never changes the decision; your answer does.
- `--no-llm` skips the AI interpretation; `--no-input` records every question as "don't
  know" (the decision is then on hold). CSV files saved by Korean Excel (CP949) are read
  too.

### 5. Fetch the data from your database (v0.4)

Instead of exporting a CSV by hand, `expcopilot fetch` runs a SQL file you write on your
database and keeps the rows as the same kind of copy in the experiment's `data/` folder.
It works with any database SQLAlchemy has a driver for.

1. Write the query in the experiment's folder: `queries/results.sql` for a confirmed
   design (the results, with the columns under "Results data to collect" in
   `design.md`), or `queries/baseline.sql` for a draft (past data: the id and the
   primary metric's columns). Name the columns with `AS` if your tables use other names.
2. Set the connection URL. It is read from the environment only, never saved, and its
   password is hidden wherever it is shown.

   ```bash
   # macOS / Linux
   export EXPCOPILOT_DB_URL='postgresql+psycopg://analyst:password@db.example.com/shop'
   ```

   ```powershell
   # Windows PowerShell
   $env:EXPCOPILOT_DB_URL = 'postgresql+psycopg://analyst:password@db.example.com/shop'
   ```

3. Run it with your database's driver. SQLAlchemy comes with `uv sync`; `--with` adds
   the driver for the run.

   ```bash
   uv run --with "psycopg[binary]" expcopilot fetch --spec experiments/<folder>/spec.json
   ```

   It prints how many rows it saved, where, and the next command (`analyze` for results,
   `baseline` for past data).

| Database | Driver (`--with`) | URL |
|---|---|---|
| PostgreSQL | `psycopg[binary]` | `postgresql+psycopg://user:password@host:5432/db` |
| MySQL | `pymysql` | `mysql+pymysql://user:password@host/db` |
| Snowflake | `snowflake-sqlalchemy` | `snowflake://user:password@account/db/schema?warehouse=wh` |
| BigQuery | `sqlalchemy-bigquery` | `bigquery://project` |
| Databricks | `databricks-sqlalchemy` | `databricks://token:<token>@<host>?http_path=<path>&catalog=<catalog>&schema=<schema>` |
| SQLite | (built in) | `sqlite:///path/to/file.db` |

See each driver's documentation for its URL options. A password with `@`, `:` or `/`
must be written percent-encoded (`@` is `%40`).

- Use a read-only account. The query runs exactly as written and the connection is
  closed without committing, but some databases apply a write at once.
- The copy is named after the SQL file and its contents (`results-1a2b3c4d.csv`), so a
  new fetch never overwrites an earlier one. Beside it, `.fetch.json` keeps the query,
  when it ran, the database (without the password) and the row count; the analysis report
  records them under "Reproducibility".
- NULL becomes an empty cell, which the data checks report as missing; nothing is
  filled in.
- Fetch the results once, after the stopping rule is met. Fetching a confirmed design's
  results before its recommended duration has passed since confirmation prints a peeking
  warning, and the analysis of that copy is put on hold (check V03): the experiment cannot
  have run that long yet, whatever the answer to U01.
- Install with SQLAlchemy outside the project folder: `pip install ".[db]"` from a
  checkout.

### In the browser (v0.2)

The same work can be done in a browser instead of the terminal.

```bash
uv run expcopilot ui
```

- Your browser opens the screen at `http://127.0.0.1:8765/`. It is open on your own
  computer only; other computers cannot reach it. Press Ctrl+C in the terminal to stop it.
- The left side lists the experiments in `experiments/`. Pick one to read its design
  document and conversation record, or continue it with "Continue this design".
- "New experiment" starts a design conversation. Tables the code computed appear between
  the messages as cards marked "Computed by code". To confirm, a card lists what the spec
  says (decision, unit, window, plan) and its warnings, with "Confirm" or "Suggest
  changes"; the full terminal confirmation screen is one click away.
- A confirmed experiment has "Analyze results". Choose the results CSV (one row per unit,
  or totals per group); a copy is saved in
  the experiment's `data/` folder (named after the file and its contents) and checked like
  `analyze` checks it. When the checks pass, answer the questions (yes, no or don't
  know), keep or turn off the AI interpretation, and analyze. When they fail, you see why
  and can still make the report, which holds the decision. The summary and the report
  appear on the screen, and "Report" shows it later.
- A draft design has "Baseline from past data": choose a CSV from before the experiment
  and the code computes the baseline (and, for a mean or ratio, its standard deviation) and
  records it in the design, as `expcopilot baseline` does.
- Both views also have "From the database" (v0.4): it shows the experiment's
  `queries/results.sql` or `queries/baseline.sql` and runs it on `EXPCOPILOT_DB_URL`, as
  `expcopilot fetch` does. Set the variable before starting the screen. The screen never
  sends SQL; it runs only the file in the experiment's folder, with the column names
  `user_id` and `variant`.
- Large files: the screen sends the file as it is and the server writes it to disk as
  it arrives. The analysis reads only the columns the design needs; in our test 3 million
  rows (51 MB) took about 7 seconds and at most 0.4 GB, and a 134 MB export with 8 unused
  columns about 3 seconds and 0.17 GB. For very large data, export totals instead.
- The files it saves (`spec.json`, `design.md`, `conversation.md`, `analysis.json`,
  `report.md`) and every calculation are the same as with `expcopilot design` and
  `expcopilot analyze`; the report's command is the `analyze` command for the saved copy.
- Set `EXPCOPILOT_LANG=ko` for Korean screen wording; experiment content follows the
  language of the request.
- Options: `--out` (experiments folder), `--port` (default 8765), `--model` (also used
  for the interpretation), `--no-browser` (only print the address).

## Without an API key

Everything except the design conversation works offline:

- `sample-size` for planning.
- Write `spec.json` by hand (copy [examples/signup/spec.json](examples/signup/spec.json)
  and edit it), then `validate --confirm` it.
- `analyze --no-llm` for the full analysis and report, without the AI interpretation.

## Statistical methods

- **Sample size:** two-sided two-proportion z-test with unpooled variance,
  n_c = (z₁₋α/₂ + z₁₋β)² · [p_c(1−p_c) + p_t(1−p_t)/k] / Δ², where k is the
  treatment-to-control ratio. Defaults: significance 0.05, power 0.80, 50:50 split. The
  MDE is applied in the primary metric's better direction.
- **Duration:** planned users ÷ new unique eligible users per day, rounded up to whole
  weeks and at least 7 days. Over 56 days is flagged.
- **Test:** the same z-test with unpooled variance, a Wald interval for the difference,
  and a log-scale interval for the relative lift. A metric is not tested when a group has
  fewer than 10 conversions or 10 non-conversions; no other test is substituted.
- **Sample ratio mismatch:** chi-square goodness of fit against the planned split,
  flagged when p < 0.001.
- **Decision guidance:** on hold if the experiment is not fully valid (a failed check, a
  planned sample not reached, or a question answered no or don't know) or the primary
  metric could not be tested; launch not recommended if the primary or any guardrail got
  significantly worse (unless the guardrail has a limit and its whole interval stays
  inside it); on hold if the primary improved but a guardrail with a limit was
  not shown to stay inside it; candidate for launch review if the primary improved
  significantly; otherwise no evidence of improvement.
- **Several treatments (v0.8, A/B/n):** one control and up to 4 treatments, every group
  with the same share. Each treatment is compared with the control alone; the primary
  metric is tested at α / k (Bonferroni, k treatments) with intervals at the same level,
  so the chance of a false positive for any treatment stays at or below α, and the
  sample size uses that level. Guardrail and secondary metrics are not corrected. The
  sample ratio check covers every group. Each treatment gets its own decision from its
  own results; treatments are never compared with each other or ranked, and when several
  are candidates for launch review, choosing one is yours.
- **Segments (v0.9):** the analysis shows the primary metric for each value of a column,
  such as platform: columns registered in the design before the experiment, and every
  other column of the results CSV (up to 10, not the id, variant, time or metrics),
  marked as looked at after the results, with every such column of the experiment so
  far. Each column's intervals are corrected for its number of values (Bonferroni), and
  Cochran's Q says whether the effect differs between segments. Exploratory only: never
  used for the decision and never sent to the AI. A column with a blank value, a single
  value or more than 10 values is not analyzed, and the report says why.
- **Guardrails** are not corrected for multiple comparisons; each one shows the worst
  change its interval allows, because "not significant" is not "safe". Secondary
  metrics are exploratory and never affect the decision.
- **Guardrail limits (v0.5, non-inferiority):** a guardrail is inside its limit when the
  harmful end of the same two-sided (1 − α) interval stays inside it, the same as a
  one-sided test at α/2; a relative limit is compared with the relative interval. Its
  sample: n_c = (z₁₋α/₂ + z₁₋β)² · v · (1 + 1/k) / m², with v = σ² and m = the limit
  (absolute), or v = (σ/μ)² and m = −ln(1 − limit) or ln(1 + limit) (relative), assuming
  the change leaves the guardrail as it is. A significant worsening whose interval stays
  inside the limit does not by itself make it "launch not recommended": the reasons name
  it, and a candidate for launch review lists deciding whether you accept it. Without a
  limit, or when the interval may go past it, a significant worsening is still "launch
  not recommended".
- **How it is tested:** reference values, cross-checks against statsmodels, and
  20,000-run simulations of the type I error rate, power and interval coverage.

## Limitations

- One control and one treatment, or up to 4 treatments (v0.8), one randomized unit
  (users, or for example customer accounts) analyzed as
  randomized with one row per unit, a fixed sample analyzed once, two-sided tests only
  (a guardrail's limit uses the harmful end of the same two-sided interval).
- Metrics (v0.3): 0/1 per unit, a number per unit (its mean, Welch t-test, such as
  revenue per user), or a numerator and a denominator per unit (their ratio of sums with
  the delta method, such as clicks per session), each as primary, guardrail or
  secondary. Means and ratios are not tested when the groups are too small for how
  skewed the values are (at least 25 x skewness squared units per group, and 30).
- Not supported: medians and other quantiles, factorial (multivariate) tests, comparing
  treatments with each other, sequential, Bayesian or CUPED analysis, one-sided tests and
  non-inferiority for primary or secondary metrics (guardrails have it, v0.5),
  multiple-comparison correction beyond the primary metric across treatments,
  segment results for guardrail or secondary metrics or as a basis for the decision,
  session
  randomization, randomizing one unit but analyzing another (for example accounts
  assigned, users analyzed), and analysis without a prior design.
- Not checked, and listed as such in every report: whether assignment was truly random,
  whether an id is one person or account, interference between groups or experiments, exposure
  logging, bot and internal traffic, novelty and seasonal effects.
- How long the experiment ran and whether it changed midway are your statements; the CSV
  has no timestamps to check them. A fetched copy records when it was fetched, which the
  analysis compares with the design's confirmation and recommended duration (V03).
- The LLM is OpenAI's (Chat Completions with tool calling). OpenAI-compatible endpoints
  via `OPENAI_BASE_URL` may work but are not supported.

## Configuration

| Variable | Purpose |
|---|---|
| `OPENAI_API_KEY` | Needed for `design` and the AI interpretation in `analyze`. Read by the OpenAI SDK. |
| `EXPCOPILOT_MODEL` | Model to use (default `gpt-6-luna`). It must support tool calling in the Chat Completions API. `design --model` overrides it for one run. |
| `OPENAI_BASE_URL` | An OpenAI-compatible endpoint. Best effort; not officially supported. |
| `EXPCOPILOT_DB_URL` | The SQLAlchemy URL of the database `fetch` and the screen's "From the database" read from. Never saved; its password is hidden wherever it is shown. |
| `EXPCOPILOT_LANG` | `ko` for Korean help, `sample-size` output and errors before a spec is read (default English). Output about an experiment always follows the language of its request. |

OpenAI bills API usage separately from ChatGPT subscriptions. The design conversation
sends only the text of the conversation and the design. The AI interpretation sends only
the design and aggregate results (counts per group); user ids and raw rows never leave
your computer.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The project documents are
[docs/PROJECT_OVERVIEW.md](docs/PROJECT_OVERVIEW.md) (goals and scope, in Korean) and
[docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) (design, rules and roadmap,
in Korean). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
