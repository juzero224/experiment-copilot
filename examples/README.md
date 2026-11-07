# Examples

`signup/` is the signup button experiment from the project overview, sized for a quick
run: baseline 10%, a 20% relative lift to detect, 1,000 new visitors a day. That gives a
planned sample of 3,839 users per group and a recommended 14 days.

| File | What it is |
|---|---|
| `signup/spec.json`, `signup/design.md` | The confirmed design |
| `signup/data/<scenario>.csv` | Results, one row per user |
| `signup/output/<scenario>/` | `analysis.json` and `report.md` for that CSV, with every question answered yes and no AI interpretation |

| Scenario | What happened | Decision guidance |
|---|---|---|
| `improvement` | The new button raised signups; errors unchanged | Candidate for launch review |
| `no_effect` | No real difference | No evidence of improvement |
| `under_sample` | Stopped at about half the planned sample | On hold |
| `srm` | Users split 55:45 instead of 50:50 | On hold |
| `cross_assigned` | Three users appear in both groups | On hold (data check fails) |
| `guardrail_worse` | Signups up, but the error rate more than doubled | Launch not recommended |

Try one yourself (no API key needed):

```bash
uv run expcopilot analyze examples/signup/data/improvement.csv --spec examples/signup/spec.json --no-llm --out my-output
```

`--out` keeps the committed outputs untouched. The data is synthetic and comes from a
fixed seed; `uv run python examples/generate.py` rebuilds every file here, and the tests
check that the committed files match.
