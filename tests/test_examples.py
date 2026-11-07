"""The committed examples match what examples/generate.py writes (W4-3).

When this fails after an intended change (report wording, version), regenerate with
`uv run python examples/generate.py`, review the diff, and commit it with the change.
"""

import importlib.util
import json
import math
from pathlib import Path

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


def test_the_committed_examples_are_up_to_date(tmp_path):
    load_generator().main(tmp_path)

    written = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    committed = sorted(
        p.relative_to(EXAMPLES / "signup") for p in (EXAMPLES / "signup").rglob("*") if p.is_file()
    )
    assert written == committed
    for name in written:
        # Text comparison: a Windows checkout may turn LF into CRLF.
        expected = (EXAMPLES / "signup" / name).read_text(encoding="utf-8")
        actual = (tmp_path / name).read_text(encoding="utf-8")
        if name.suffix == ".json":
            assert same(json.loads(actual), json.loads(expected)), name
        else:
            assert actual == expected, name


def test_example_outputs_use_the_same_paths_on_every_os():
    for folder in (EXAMPLES / "signup" / "output").iterdir():
        analysis = json.loads((folder / "analysis.json").read_text(encoding="utf-8"))
        report_md = (folder / "report.md").read_text(encoding="utf-8")
        recorded = [
            line
            for line in report_md.splitlines()
            if line.startswith(("- Input:", "- Spec:", "- Command:"))
        ]

        assert analysis["input"]["path"] == f"examples/signup/data/{folder.name}.csv"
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
