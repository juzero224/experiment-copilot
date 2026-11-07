"""The committed examples match what examples/generate.py writes (W4-3).

When this fails after an intended change (report wording, version), regenerate with
`uv run python examples/generate.py`, review the diff, and commit it with the change.
"""

import importlib.util
from pathlib import Path

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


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
        assert (tmp_path / name).read_text(encoding="utf-8") == expected, name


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
