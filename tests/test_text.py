"""Output language and the Korean dictionary (docs/IMPLEMENTATION_PLAN.md D-41).

The dictionary is checked against the source: every sentence the code translates must
have a Korean sentence that uses only the values the code passes, and every Korean
sentence must still be used. A missing sentence would otherwise surface as a KeyError
in front of a Korean user.
"""

import ast
import string
import typing
from pathlib import Path

import pytest

from experiment_copilot import (
    analysis_report,
    checks,
    cli_baseline,
    cli_ui_design,
    cli_ui_strings,
    config,
    dashboard_html,
    decision,
    design,
    design_html,
    design_report,
    impact,
    interim,
    report,
    report_charts,
    report_explore,
    report_html,
    report_impact,
    report_results,
    report_segments,
    report_trend,
    stats,
    stats_means,
    stats_noninferiority,
    text,
)
from experiment_copilot.agent import client, design_agent
from experiment_copilot.analysis_models import Validity
from experiment_copilot.cli_design import NO_API_KEY_HELP
from experiment_copilot.models import ExperimentSpec, Metric, Source, ValidationIssue, Variant
from experiment_copilot.text_ko import KO

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "experiment_copilot"
TRANSLATORS = {"t", "HELP"}  # text.translator(...) results; text.tr takes lang first


def fields(sentence: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(sentence) if name}


def translated_calls() -> dict[str, list[set[str] | None]]:
    """English sentence -> the keyword names passed at each call site (None: unknown)."""
    found: dict[str, list[set[str] | None]] = {}
    for path in PACKAGE.rglob("*.py"):
        if path.name == "text_ko.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id in TRANSLATORS:
                args = node.args
            elif (isinstance(func, ast.Attribute) and func.attr == "tr") or (
                isinstance(func, ast.Name) and func.id == "tr"
            ):
                args = node.args[1:]
            else:
                continue
            if not args:
                continue
            assert not isinstance(args[0], ast.JoinedStr), f"{path.name}:{node.lineno} f-string"
            if isinstance(args[0], ast.Constant) and isinstance(args[0].value, str):
                names = {k.arg for k in node.keywords}
                found.setdefault(args[0].value, []).append(None if None in names else names)
    return found


RAISED = {"MissingApiKeyError", "LLMError", "LoginError"}


def llm_error_templates() -> set[str]:
    """Messages the client and the ChatGPT sign-in raise, as templates: those written where
    they are raised, _describe's, and the client's constants."""
    names = ("client.py", "chatgpt_auth.py", "chatgpt_login.py")
    trees = [ast.parse((PACKAGE / "agent" / n).read_text(encoding="utf-8")) for n in names]
    templates = {client.CUT_OFF, *client.PLAN_CODES.values()}
    for node in (node for tree in trees for node in ast.walk(tree)):
        if isinstance(node, ast.FunctionDef) and node.name == "_describe":
            for ret in ast.walk(node):
                if isinstance(ret, ast.Return) and isinstance(ret.value, ast.Tuple):
                    first = ret.value.elts[0]
                    templates.add(first.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in RAISED
            and isinstance(node.args[0], ast.Constant)
        ):
            templates.add(node.args[0].value)
    return templates


def literal_values(model, field: str) -> set[str]:
    annotation = model.model_fields[field].annotation
    return set(typing.get_args(annotation))


# Sentences translated through a variable: wording constants and model values.
CONSTANTS = {
    *(check for _, check in checks.DATA_CHECKS),
    *checks.SEVERAL_CHECKS.values(),
    *design.SEVERAL_GROUPS.values(),
    *checks.TOTALS_CHECKS.values(),
    *checks.NUMERIC_CHECKS.values(),
    *(item for _, item in checks.UNVERIFIABLE),
    *decision.DECISION_LABELS.values(),
    *decision.NEXT_ACTIONS.values(),
    *analysis_report.DATA_STATUS.values(),
    *report_html.COUNTS.values(),
    dashboard_html.EXPLORED,
    dashboard_html.EMPTY,
    dashboard_html.LOOKS,
    design_html.HINT,
    impact.NO_PLAN,
    impact.NO_VOLUME,
    impact.RATIO,
    impact.NOT_CANDIDATE,
    impact.NO_CANDIDATE,
    report_impact.DESIGN_HEADING,
    report_impact.REPORT_HEADING,
    report_impact.ASSUMPTIONS,
    report_impact.SMALLER,
    report_impact.RANGE,
    *report_impact.WORTH.values(),
    *design_report.VALUE_LABEL.values(),
    *analysis_report.USER_STATUS.values(),
    *analysis_report.VALIDITY_TEXT.values(),
    analysis_report.VALID_FROM_TOTALS,
    analysis_report.VALID_FROM_TOTALS_SEVERAL,
    *analysis_report.RESULTS_HEADING.values(),
    *report_results.OUTCOME_TEXT.values(),
    stats.SAMPLE_SIZE_METHOD,
    stats.TEST_METHOD,
    *stats.SAMPLE_SIZE_ASSUMPTIONS,
    stats.DURATION_ASSUMPTION,
    stats_means.MEAN_TEST_METHOD,
    stats_means.RATIO_TEST_METHOD,
    stats_means.MEAN_SAMPLE_SIZE_METHOD,
    *stats_means.MEAN_SAMPLE_SIZE_ASSUMPTIONS,
    stats_noninferiority.NONINFERIORITY_SAMPLE_SIZE_METHOD,
    stats_noninferiority.NONINFERIORITY_ASSUMPTION,
    *report_results.MARGIN_VERDICTS.values(),
    report_charts.REFERENCE,
    report_explore.HEADING,
    report_segments.HEADING,
    report_segments.INTRO,
    report_segments.POSTHOC,
    report_explore.INTRO,
    *report_explore.PARTS.values(),
    report_trend.SO_FAR,
    report_trend.DAILY_INTERVALS,
    report_trend.DIFFERENCE_TITLE,
    report_trend.RELATIVE_TITLE,
    NO_API_KEY_HELP,
    interim.INVALID_WARNING,
    *report.VOLUME_LABELS.values(),
    *(sentence for row in design_report.HOW_TO_READ for sentence in row if sentence != "-"),
    design_agent.INVALID_CALLS_NOTICE,
    *design_agent.MISSING_LABELS.values(),
    *cli_baseline.LABELS.values(),
    *cli_ui_strings.STRINGS,
    *cli_ui_design.NOT_WAITING.values(),
    *typing.get_args(design_agent.Ending),
    *literal_values(Variant, "role"),
    *literal_values(Metric, "role"),
    *literal_values(Metric, "type"),
    *literal_values(Metric, "desired_direction"),
    *literal_values(ExperimentSpec, "status"),
    *literal_values(ValidationIssue, "severity"),
    *literal_values(Validity, "status"),
    "relative",
    "absolute",  # DesignInputs.mde_type
    *(source.value for source in Source),
}


def test_every_translated_sentence_has_korean_with_the_values_it_is_given():
    for english, call_sites in translated_calls().items():
        assert english in KO, f"missing Korean for {english!r}"
        for names in call_sites:
            if names is None:
                continue
            assert fields(english) <= names, english
            assert fields(KO[english]) <= names, f"Korean uses a value not given: {english!r}"


def test_wording_constants_and_values_have_korean():
    for english in CONSTANTS | llm_error_templates():
        assert english in KO, f"missing Korean for {english!r}"
        assert fields(KO[english]) <= fields(english), english


def test_every_korean_sentence_is_still_used():
    used = set(translated_calls()) | CONSTANTS | llm_error_templates()

    assert set(KO) - used == set()


def test_korean_sentences_avoid_particles_that_depend_on_a_value():
    # 이/가, 을/를, 은/는 directly after a value would be wrong for half of the values.
    for english, korean in KO.items():
        for particle in ("}이 ", "}가 ", "}을 ", "}를 ", "}은 ", "}는 "):
            assert particle not in korean, (english, korean)


def test_language_follows_the_request():
    assert text.language("회원가입 버튼을 바꾸면 가입이 늘까?") == "ko"
    assert text.language("Will a new button raise signups? 네") == "ko"
    assert text.language("Will a new button raise signups?") == "en"


def test_english_is_returned_as_written_and_korean_is_looked_up():
    assert text.tr("en", "{days} days", days=21) == "21 days"
    assert text.tr("ko", "{days} days", days=21) == "21일"
    assert text.tr("en", "Status") == "Status"
    with pytest.raises(KeyError):
        text.tr("ko", "A sentence nobody translated.")


def test_unit_name_translates_only_the_default_unit():
    assert text.unit_name("user", "en") == "user"
    assert text.unit_name("user", "ko") == "사용자"
    assert text.unit_name("고객사", "ko") == "고객사"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "en"), ("", "en"), ("ko", "ko"), ("KO_kr", "ko"), ("en", "en"), ("fr", "en")],
)
def test_env_language_reads_expcopilot_lang(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("EXPCOPILOT_LANG", raising=False)
    else:
        monkeypatch.setenv("EXPCOPILOT_LANG", value)

    assert config.env_language() == expected
