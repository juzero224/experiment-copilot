# Examples

`signup/` is the signup button experiment from the project overview, sized for a quick
run: baseline 10%, a 20% relative lift to detect, 1,000 new visitors a day. That gives a
planned sample of 3,839 users per group and a recommended 14 days.

| File | What it is |
|---|---|
| `signup/spec.json`, `signup/design.md` | The confirmed design |
| `signup/data/<scenario>.csv` | Results, one row per user (`improvement_totals.csv`: the same improvement data as totals per variant) |
| `signup/output/<scenario>/` | `analysis.json` and `report.md` for that CSV, with every question answered yes and no AI interpretation |

| Scenario | What happened | Decision guidance |
|---|---|---|
| `improvement` | The new button raised signups; errors unchanged. Its `assigned_at` dates show the 14-day period (V04), so U01 is not asked | Candidate for launch review |
| `no_effect` | No real difference | No evidence of improvement |
| `under_sample` | Stopped at about half the planned sample | On hold |
| `srm` | Users split 55:45 instead of 50:50 | On hold |
| `cross_assigned` | Three users appear in both groups | On hold (data check fails) |
| `guardrail_worse` | Signups up, but the error rate more than doubled | Launch not recommended |
| `improvement_totals` | `improvement` exported as totals (`variant,users,...`): the same statistics, plus question U05 | Candidate for launch review |

Try one yourself (no API key needed):

```bash
uv run expcopilot analyze examples/signup/data/improvement.csv --spec examples/signup/spec.json --no-llm --out my-output
```

`--out` keeps the committed outputs untouched. The data is synthetic and comes from a
fixed seed; `uv run python examples/generate.py` rebuilds every file in `signup/`, and
the tests check that the committed files match.

## Two new buttons (A/B/n, v0.8)

`buttons_abn/` is the same signup experiment with two new buttons: `B` a new design and
`C` a larger current button. With two treatments every group gets a third of the
visitors, and each button is compared with the current one at 0.05 / 2 = 0.025
(Bonferroni), so the plan needs 4,648 users per group, 13,944 in total, and 14 days.
Each button gets its own decision; the buttons are not compared with each other. The
design registers `platform` as a segment (v0.9), so each report also shows signups by
platform, exploratory only.

| Scenario | What happened | Decision guidance |
|---|---|---|
| `one_better` | `B` raised signups; `C` did not | `B`: candidate for launch review; `C`: no evidence of improvement |
| `both_better` | Both raised signups | Both candidates; the report says they were not compared, so choosing one is yours |
| `one_harms` | Both raised signups, but `B` also raised errors | `B`: launch not recommended; `C`: candidate for launch review |

```bash
uv run expcopilot analyze examples/buttons_abn/data/one_better.csv --spec examples/buttons_abn/spec.json --no-llm --out my-output
```

## A Korean case from design to report

`trial_ko/` is a whole experiment in Korean: a subscription service asks whether a
14-day free trial (B) turns more trial users into paying ones within 30 days than the
current 7-day trial (A). The request is in Korean, so the design and the reports are
too. The data is made up from a fixed seed: 21,000 users who started a trial over 14
days, with their channel, platform and start date.

| File | What it is |
|---|---|
| `trial_ko/spec.json`, `trial_ko/design.md` | The confirmed design: paid within 30 days as the primary metric (8% now, a relative 15% lift to detect, 8,565 users per group and 14 days), refund requests as a guardrail with a 1 point limit, first-month revenue as a secondary metric, and the signup channel registered as a segment |
| `trial_ko/data/results.csv` | The results, one row per user |
| `trial_ko/output/results/` | `analysis.json`, `report.md` and `report.html`: a candidate for launch review, refunds shown inside their limit, the effect by channel (it differs: larger for ads) and by platform (looked at after the results), and the look at the data with the revenue distribution and the trend by day |

The design was written as a draft `spec.json` and confirmed as `expcopilot validate
--confirm` does; the analysis is what this gives when every question is answered yes:

```bash
uv run expcopilot analyze examples/trial_ko/data/results.csv --spec examples/trial_ko/spec.json --no-llm --out my-output
```

## A design conversation in Korean

`studio_call/` is one real `expcopilot design` run (model `gpt-6-luna`, 2026-12-25) of a
made-up case: some craft studios that join a class-booking platform have not opened a
class ten days later, and the team wants to call them but does not know what experiment
to run. The request is in Korean, so every file is in Korean.

| File | What it is |
|---|---|
| `studio_call/conversation.md` | The conversation, as `design` records it |
| `studio_call/spec.json`, `studio_call/design.md` | The confirmed design: studios as the unit, a class with a booking within 30 days as the primary metric, requests to leave the platform as the guardrail, 160 studios per group |

The user's side was played by a second model that held a fact sheet of the case and
answered only what it was asked. Every fact and number in that sheet (a 30% success rate,
2 new studios a day, a 15-point lift worth the calls) is made up. Model output varies, so
these files are not regenerated or checked by the tests.
