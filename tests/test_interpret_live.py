"""The result interpretation with the real model (docs/IMPLEMENTATION_PLAN.md §5.6, §9.1).

Excluded from the default run. Run with `uv run pytest -m llm -s` and OPENAI_API_KEY set to
see the interpretations; each case makes one or two small requests.
"""

import os
import re

import pytest
from csvdata import ANALYZED_AT, SCENARIO_B, designed_spec, results_csv

from experiment_copilot.agent.client import OpenAIClient
from experiment_copilot.agent.interpret import interpret
from experiment_copilot.analysis import analyze
from experiment_copilot.data import check_quality, load_csv

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not os.environ.get("OPENAI_API_KEY"), reason="needs OPENAI_API_KEY"),
]

YES = {f"U0{i}": "yes" for i in range(1, 5)}
# A letter that is neither Hangul nor ASCII: the reply drifted from the request's language.
FOREIGN_LETTER = re.compile(r"[^\W\d_a-zA-Z가-힣ㄱ-ㅎㅏ-ㅣ]")
CASES = {
    "launch_candidate": SCENARIO_B,
    "interim": {"A": (9000, 900, 90), "B": (9000, 1000, 160)},
    "no_clear_benefit": {"A": (14800, 1480, 148), "B": (14760, 1500, 151)},
}


@pytest.mark.parametrize("case", CASES)
def test_the_interpretation_passes_its_checks(tmp_path, spec_data_ko, case):
    spec = designed_spec(spec_data_ko)  # a Korean request, as most users write (D-41)
    loaded = load_csv(results_csv(tmp_path / "results.csv", CASES[case]))
    result = analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)

    note, warning = interpret(OpenAIClient(), result, spec)

    print(f"\n[{case}] {result.decision.code}, {result.validity.status}")
    if note is not None:
        print(note.model_dump_json(indent=2))
    assert warning is None, warning
    text = " ".join([note.summary, note.interpretation, *note.limitations, *note.next_actions])
    assert not FOREIGN_LETTER.search(text)


def test_variants_described_with_numbers_are_called_by_key(tmp_path, spec_data_ko):
    """Variant descriptions with digits, such as a trial length or a button label (§5.6):
    the model calls the variants by key, so the interpretation passes the digit check."""
    spec_data_ko["variants"][0]["description"] = "지금 버튼, 문구 '1분 만에 가입'"
    spec_data_ko["variants"][1]["description"] = "새 버튼, 문구 '30초 만에 가입'"
    spec = designed_spec(spec_data_ko)
    loaded = load_csv(results_csv(tmp_path / "results.csv", SCENARIO_B))
    result = analyze(spec, loaded, check_quality(loaded, spec), YES, ANALYZED_AT)

    note, warning = interpret(OpenAIClient(), result, spec)

    if note is not None:
        print(note.model_dump_json(indent=2))
    assert warning is None, warning
