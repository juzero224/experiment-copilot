"""How an A/B/n result is shown (docs/IMPLEMENTATION_PLAN.md §10.2.4, §5.6, D-68): report.md,
report.html with its charts and time trend, the terminal summary, the AI interpretation,
design.md and the `sample-size` command. One treatment keeps every output as it was; the
golden files and the examples check that."""

import json

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, asked, designed_spec, results_csv
from fakes import FakeLLMClient, call
from test_analysis_abn import BASE, HARM, LIFT, YES, with_c
from typer.testing import CliRunner

from experiment_copilot import cli_analyze, history, report_html
from experiment_copilot.agent.interpret import SEVERAL_TOOL, interpret, payload
from experiment_copilot.agent.prompts import INTERPRET_SEVERAL, INTERPRET_SYSTEM_PROMPT
from experiment_copilot.analysis import analyze
from experiment_copilot.analysis_report import render_report
from experiment_copilot.cli import app
from experiment_copilot.data import check_quality, load_csv
from experiment_copilot.design_report import render_design

GROUPS = {"A": BASE, "B": HARM, "C": LIFT}


def analyzed(tmp_path, data, groups=GROUPS, path=None):
    spec = designed_spec(data)
    loaded = load_csv(path or results_csv(tmp_path / "results.csv", groups))
    quality = check_quality(loaded, spec)
    result = analyze(spec, loaded, quality, asked(YES, spec, loaded, quality), ANALYZED_AT)
    return result, spec


def rendered(result, spec):
    return render_report(result, spec, spec_path="spec.json", command="expcopilot analyze")


def test_report_md_gives_each_treatment_its_decision(tmp_path, spec_data):
    report = rendered(*analyzed(tmp_path, with_c(spec_data)))

    # Each treatment's decision in the conclusion, before anything else (D-73).
    assert (
        report.index("## Conclusion")
        < report.index("### Variant `B`")
        < report.index("## Experiment")
    )
    variant_c = report.split("### Variant `C`")[1].split("### Next steps")[0]
    assert "- **Primary metric:** `signup` 10.00% → 11.50% (+1.50 pp, 97.5% CI" in variant_c
    assert "Each treatment is compared with the control at 0.05 / 2 = 0.025 (Bonferroni)" in report
    assert "| Metric | Variant | Control | Treatment | Difference (CI) |" in report
    assert "| `had_error` | `B` | 1.00% (180 / 18,000) | 1.50% (270 / 18,000) |" in report
    assert "2 guardrail comparisons (each guardrail for each of the 2 treatments)" in report
    assert "### Variant `B`\n\n**Launch not recommended**" in report
    assert "### Variant `C`\n\n**Candidate for launch review" in report
    assert "#### Check before launch" in report
    assert "this guidance does not rank them" in report
    assert "- `B`: Do not launch." in report  # next steps say whose they are
    assert '- `C`: Review the "Check before launch" list' in report
    assert "after every group reaches the planned sample" in report
    # Nothing ranks the treatments or calls one better.
    assert "better" not in report.replace("which is better", "")


def test_two_candidates_get_the_note_in_the_conclusion(tmp_path, spec_data):
    groups = {"A": BASE, "B": LIFT, "C": LIFT}

    report = rendered(*analyzed(tmp_path, with_c(spec_data), groups))

    assert report.count("They were not compared with each other") == 1  # once (D-73)


def test_report_md_in_korean(tmp_path, spec_data_ko):
    report = rendered(*analyzed(tmp_path, with_c(spec_data_ko)))

    assert "### 변형 `B`\n\n**출시 비권장**" in report
    assert "각 처리군을 대조군과 0.05 / 2 = 0.025(Bonferroni)로 비교하고 97.5% 신뢰구간" in report
    assert "| 지표 | 변형 | 대조군 | 처리군 |" in report
    assert "### 변형 `C`" in report
    assert "모든 그룹이 계획 표본" in report


def test_report_html_draws_every_group_and_treatment(tmp_path, spec_data):
    result, spec = analyzed(tmp_path, with_c(spec_data))
    report = rendered(result, spec)

    page = report_html.document(result, spec, report)

    assert ".viz-s2{--viz-series:#eb6834}" in page
    assert page.count('<path class="viz-treat viz-s2"') == 2  # one bar per metric
    assert page.count('<path class="viz-treat"') == 2
    assert page.count('<rect class="viz-fill') == 3  # a meter per group
    assert page.count('<g class="viz-ci viz-s2">') == 2  # C's interval in each metric
    assert "signup · primary · B: improved (significant); C: improved (significant)" in page
    assert "Treatment C" in page


def test_one_treatment_adds_no_treatment_colors(tmp_path, spec_data):
    result, spec = analyzed(tmp_path, spec_data, SCENARIO_B)

    page = report_html.document(result, spec, rendered(result, spec))

    assert "viz-s2" not in page and result.decisions is None


def test_the_time_trend_has_a_figure_per_metric_and_treatment(tmp_path, spec_data):
    lines = ["user_id,variant,signup,had_error,assigned_at"]
    for key, (users, signups, errors) in {
        "A": (600, 60, 12),
        "B": (600, 90, 12),
        "C": (600, 70, 15),
    }.items():
        lines += [
            f"{key}{i:04d},{key},{int(i < signups)},{int(i < errors)},2026-11-0{1 + i % 3}"
            for i in range(users)
        ]
    path = tmp_path / "trend.csv"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result, spec = analyzed(tmp_path, with_c(spec_data), path=path)

    trend = result.exploration.trend
    assert [(m.metric, m.treatment) for m in trend.metrics] == [
        ("signup", "B"),
        ("signup", "C"),
        ("had_error", "B"),
        ("had_error", "C"),
    ]
    final = trend.metrics[1].points[-1]
    signup_c = next(m for m in result.metrics if (m.metric, m.treatment.variant) == ("signup", "C"))
    assert (final.abs_diff, final.abs_ci) == (signup_c.abs_diff, signup_c.abs_ci)  # α / k too
    page = report_html.document(result, spec, rendered(result, spec))
    assert '<figure class="viz-figure viz-s2" data-metric="signup">' in page
    assert page.count('data-metric="signup"') == 3  # the result figure and one per treatment
    assert "Control A</span>" in page and "Treatment C</span>" in page  # the legend


def test_the_terminal_summary_lists_each_treatment(tmp_path, spec_data):
    result, _ = analyzed(tmp_path, with_c(spec_data), {"A": BASE, "B": LIFT, "C": LIFT})

    lines = cli_analyze.summary_lines(result, tmp_path, "en")

    assert lines[0] == "Decision guidance for each treatment, each compared with the control:"
    assert "  `B`: Candidate for launch review — the final decision is yours" in lines
    assert any(line.startswith("Several treatments are candidates") for line in lines)


def test_history_counts_the_smallest_group(tmp_path, spec_data):
    groups = {"A": BASE, "B": (9000, 1035, 90), "C": LIFT}

    result, _ = analyzed(tmp_path, with_c(spec_data), groups)

    assert history.sample_progress(result) == pytest.approx(9000 / 17860)


def several_answer(**changes):
    args = {
        "decision_echo": ["DO_NOT_LAUNCH", "LAUNCH_CANDIDATE"],
        "validity_echo": "valid",
        "summary": "One version raised signups without more errors.",
        "interpretation": "Each version was compared with the current button only.",
        "limitations": ["Novelty may fade."],
        "next_actions": ["Look into the errors."],
    }
    return call("write_interpretation", **(args | changes))


def test_the_interpretation_echoes_each_treatments_decision(tmp_path, spec_data):
    result, spec = analyzed(tmp_path, with_c(spec_data))
    fake = FakeLLMClient([several_answer()])

    note, warning = interpret(fake, result, spec)

    assert warning is None and note is not None
    request = fake.requests[0]
    assert request["tools"] == [SEVERAL_TOOL]
    assert request["messages"][0]["content"] == INTERPRET_SYSTEM_PROMPT + INTERPRET_SEVERAL
    sent = payload(result, spec)
    assert "decision" not in sent
    assert [(d["treatment"], d["code"]) for d in sent["decisions"]] == [
        ("B", "DO_NOT_LAUNCH"),
        ("C", "LAUNCH_CANDIDATE"),
    ]
    assert "provisional" not in sent["decisions"][0]


@pytest.mark.parametrize("echo", [["LAUNCH_CANDIDATE", "DO_NOT_LAUNCH"], ["DO_NOT_LAUNCH"]])
def test_an_interpretation_that_reads_the_decisions_differently_is_dropped(
    tmp_path, spec_data, echo
):
    result, spec = analyzed(tmp_path, with_c(spec_data))
    fake = FakeLLMClient([several_answer(decision_echo=echo), several_answer()])

    note, warning = interpret(fake, result, spec)

    assert note is None and warning


def test_design_md_with_two_treatments(spec_data):
    design = render_design(designed_spec(with_c(spec_data)))

    assert "| Each treatment group (2 treatments) | 17,860 users |" in design
    assert "| Total | 53,580 users |" in design
    assert "- **Q06** No id appears in more than one group." in design
    assert "- **V02** Every group reached the planned sample size." in design
    assert "before every group reached the planned sample size" in design
    assert "at 0.05 / 2 = 0.025 (Bonferroni)" in design
    assert "| D032 | info |" in design


runner = CliRunner()


def test_sample_size_with_two_treatments():
    result = runner.invoke(
        app, ["sample-size", "--baseline", "0.10", "--mde-rel", "0.10", "--treatments", "2"]
    )

    assert result.exit_code == 0, result.output
    assert "17,860 users" in result.output and "53,580 users" in result.output
    assert "at 0.05 / 2 = 0.025 (Bonferroni)" in result.output
    assert "after every group reaches the planned size" in result.output


def test_sample_size_json_with_two_treatments():
    result = runner.invoke(
        app,
        ["sample-size", "--baseline", "0.10", "--mde-rel", "0.10", "--treatments", "2", "--json"],
    )

    data = json.loads(result.output)
    assert (data["treatments"], data["alpha_per_treatment"]) == (2, 0.025)
    assert (data["sample_size"]["n_control"], data["sample_size"]["n_total"]) == (17_860, 53_580)


def test_sample_size_json_with_one_treatment_has_no_new_keys():
    result = runner.invoke(
        app, ["sample-size", "--baseline", "0.10", "--mde-rel", "0.10", "--json"]
    )

    assert "treatments" not in json.loads(result.output)


def test_sample_size_table_with_three_treatments():
    result = runner.invoke(
        app,
        [
            "sample-size",
            "--baseline",
            "0.10",
            "--table",
            "--treatments",
            "3",
            "--daily-users",
            "2000",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "19,672" in result.output and "0.05 / 3 = 0.01667 (Bonferroni)" in result.output


@pytest.mark.parametrize(
    "extra", [["--treatments", "2", "--treatment-share", "0.5"], ["--treatments", "5"]]
)
def test_sample_size_rejects_an_unequal_split_or_too_many_treatments(extra):
    result = runner.invoke(app, ["sample-size", "--baseline", "0.10", "--mde-rel", "0.10", *extra])

    assert result.exit_code == 2
