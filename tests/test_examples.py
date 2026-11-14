"""The committed examples match what examples/generate.py writes (W4-3).

When this fails after an intended change (report wording, version), regenerate with
`uv run python examples/generate.py`, review the diff, and commit it with the change.
"""

import importlib.util
import json
import math
from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def same(a, b) -> bool:
    """Equal JSON values, allowing float noise in the last digits between OS math libraries."""
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-15)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def load_generator():
    spec = importlib.util.spec_from_file_location("generate", EXAMPLES / "generate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("example", "build"),
    [("signup", "main"), ("buttons_abn", "main_abn"), ("trial_ko", "main_trial")],
)
def test_the_committed_examples_are_up_to_date(tmp_path, example, build):
    getattr(load_generator(), build)(tmp_path)

    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    committed = sorted(
        p.relative_to(EXAMPLES / example) for p in (EXAMPLES / example).rglob("*") if p.is_file()
    )
    assert written == committed
    for name in written:
        # Text comparison: a Windows checkout may turn LF into CRLF.
        expected = (EXAMPLES / example / name).read_text(encoding="utf-8")
        actual = (tmp_path / name).read_text(encoding="utf-8")
        if name.suffix == ".json":
            assert same(json.loads(actual), json.loads(expected)), name
        else:
            assert actual == expected, name


@pytest.mark.parametrize("example", ["signup", "buttons_abn", "trial_ko"])
def test_example_outputs_use_the_same_paths_on_every_os(example):
    for folder in (EXAMPLES / example / "output").iterdir():
        analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
        report_md = (folder / "report.md").read_text(encoding="utf-8")
        recorded = [  # input, spec and command, in English or Korean
            line
            for line in report_md.splitlines()
            if line.startswith("- ") and f"examples/{example}/" in line
        ]

        assert analysis["input"]["path"] == f"examples/{example}/data/{folder.name}.csv"
        assert len(recorded) == 3 and not any("\\" in line for line in recorded), folder.name


def test_every_scenario_is_in_the_examples():
    scenarios = load_generator().SCENARIOS

    assert set(scenarios) == {
        "improvement",
        "no_effect",
        "under_sample",
        "srm",
        "cross_assigned",
        "guardrail_worse",
    }
    assert {decision for *_, decision in scenarios.values()} == {
        "LAUNCH_CANDIDATE",
        "NO_CLEAR_BENEFIT",
        "HOLD",
        "DO_NOT_LAUNCH",
    }


def test_the_ab_n_example_has_a_scenario_for_each_case():
    """One treatment better, both, and one with a worse guardrail (D-68)."""
    expected = {name: decisions for name, (_, decisions) in load_generator().ABN_SCENARIOS.items()}

    assert expected == {
        "one_better": {"B": "LAUNCH_CANDIDATE", "C": "NO_CLEAR_BENEFIT"},
        "both_better": {"B": "LAUNCH_CANDIDATE", "C": "LAUNCH_CANDIDATE"},
        "one_harms": {"B": "DO_NOT_LAUNCH", "C": "LAUNCH_CANDIDATE"},
    }


def test_the_korean_trial_example_is_korean_from_design_to_report():
    """The request is Korean, so every document is (D-41); the design was confirmed
    without errors and the result shows the charts, the time trend and the segments."""
    root = EXAMPLES / "trial_ko"
    design = (root / "design.md").read_text(encoding="utf-8")
    report = (root / "output" / "results" / "report.md").read_text(encoding="utf-8")
    page = (root / "output" / "results" / "report.html").read_text(encoding="utf-8")
    spec = json.loads((root / "spec.json").read_text(encoding="utf-8"))

    assert spec["status"] == "designed"
    assert not [i for i in spec["validation"] if i["severity"] == "error"]
    assert design.startswith("# 실험 설계서: 무료 체험 기간 14일 연장")
    assert "| 의사결정 가이드 | 출시 검토 후보 — 최종 결정은 사용자 |" in report
    assert "+1.00%p: 비열등" in report
    assert "## 세그먼트 분석 (탐색적, 판단에 쓰지 않음)" in report
    assert "데이터 살펴보기" in page and "시간에 따른 추이" in page
