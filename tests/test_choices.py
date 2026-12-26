"""Questions with options to pick from (docs/IMPLEMENTATION_PLAN.md §5.2, D-81)."""

import copy
import json

import pytest
from fakes import FakeLLMClient, call, calls, text
from test_cli_design import REQUEST, run, use_fake
from test_design_agent import Recorder, new_spec, structure, tool_results
from test_design_agent import run as converse

from experiment_copilot import cli_ui_design, config, conversation_log, design
from experiment_copilot.agent import choices
from experiment_copilot.agent.client import Reply
from experiment_copilot.agent.tool_types import OfferChoicesArgs
from experiment_copilot.agent.tools import execute
from experiment_copilot.models import ExperimentSpec


def option(label, **words):
    details = {"what": f"{label}: 뜻", "good": "섞이지 않아요.", "catch": "더 오래 걸려요."}
    return {"label": label, "measures": "", "random_control": False} | details | words


UNIT = {
    "question": "무엇을 단위로 나눌까요?",
    "options": [option("고객사 단위로 나눌게요"), option("사용자 단위로 나눌게요")],
    "recommended": 1,
}
CONTROL = {
    "question": "대조군은 무엇을 받나요?",
    "options": [option("지금처럼 둘게요"), option("한 달 뒤에 보낼게요")],
    "recommended": 1,
}
ASK = {"message": "상황을 저장했어요.", "questions": [UNIT, CONTROL]}


def offered(spec, *questions, said=()):
    arguments = json.dumps({"message": "저장했어요.", "questions": list(questions)})
    return execute(spec, "offer_choices", arguments, list(said))


def mde(*labels, recommended=0):
    question = "얼마나 오르면 바꿀 가치가 있나요?"
    return {"question": question, "options": [*map(option, labels)], "recommended": recommended}


@pytest.fixture
def known(spec_data):
    """A design whose baseline is recorded and whose MDE is not."""
    data = copy.deepcopy(spec_data)
    data["inputs"] |= {"mde": None, "mde_type": None}
    return design.recompute(ExperimentSpec.model_validate(data))


def test_options_are_shown_and_change_nothing():
    spec = new_spec()

    outcome = offered(spec, UNIT, CONTROL)

    assert outcome.result["ok"] and outcome.spec == spec and not outcome.invalid_call
    assert [q.question for q in outcome.asked.questions] == [UNIT["question"], CONTROL["question"]]


@pytest.mark.parametrize(
    ("second", "recommended", "problem"),
    [
        (option("나"), 0, "recommend one option"),
        (option("나"), 3, "the number of an option"),
        (option("나"), -1, "the number of an option"),
        (option("가"), 1, "its own label"),
        (option("나\n다"), 1, "its own label"),
        (option(" "), 1, "its own label"),
        (option("나", what="8일 동안 봅니다."), 1, "did not say: 8"),
        (option("나", good="업계 평균은 3%예요."), 1, "did not say: 3"),
        (option("나", catch="４주가 걸려요."), 1, "did not say: 4"),
    ],
)
def test_options_that_break_a_rule_are_not_shown(second, recommended, problem):
    asked = {"question": "어떻게 할까요?", "options": [option("가"), second]}
    outcome = offered(new_spec(), asked | {"recommended": recommended})

    assert outcome.asked is None and not outcome.result["ok"]
    assert problem in outcome.result["error"]


def test_a_number_the_model_made_up_is_refused_in_the_question_too():
    asked = UNIT | {"question": "14일 동안 볼까요?"}

    assert "did not say: 14" in offered(new_spec(), asked).result["error"]
    assert offered(new_spec(), asked, said=["14일이면 충분해"]).result["ok"]


def test_a_count_in_the_recommended_option_does_not_cost_the_recommendation():
    """The model once answered "do not recommend a value" by recommending nothing."""
    once = UNIT | {"options": [option("전화를 1회 할게요"), option("메일만 보낼게요")]}

    refused = offered(new_spec(), once).result["error"]

    assert "did not say: 1." in refused and "Keep the recommendation" in refused
    assert "do not recommend" not in refused


def test_the_recommendation_is_marked_once():
    marked = UNIT | {"options": [option("고객사 단위 (추천)"), option("By user (Recommended)")]}
    asked = offered(new_spec(), marked).asked
    assert [o.label for o in asked.questions[0].options] == ["고객사 단위", "By user"]
    assert "\n1. 고객사 단위 (추천)\n" in choices.written(asked, "ko")


def methods(*changes, said=("전화의 효과를 알고 싶어요", "표준 절차로 넣을지 정하려고요")):
    """Two methods to compare, each with the given changes."""
    calling = option(
        "전화한 쪽과 안 한 쪽 비교", measures="전화가 등록을 늘리는지", random_control=True
    )
    later = option("한쪽은 나중에 전화", measures="먼저 받은 쪽이 앞서는지", random_control=True)
    options = [o | change for o, change in zip((calling, later), changes or ({}, {}), strict=True)]
    question = {"question": "어떤 방법으로 시험할까요?", "options": options, "recommended": 1}
    return offered(new_spec(), question, said=said)


def test_every_method_says_what_it_measures():
    """D-82: methods are compared by what each of them tells the user."""
    assert "   - 측정하는 것: 전화가 등록을 늘리는지" in choices.written(methods().asked, "ko")

    assert "say for every method" in methods({}, {"measures": " "}).result["error"]
    assert "did not say: 45" in methods({"measures": "45일의 차이"}, {}).result["error"]


def test_methods_are_compared_after_the_users_situation_is_known():
    early = methods(said=["전화의 효과를 어떻게 알아볼까요?"])
    assert "Ask first, in a plain message" in early.result["error"] and early.asked is None
    assert offered(new_spec(), UNIT, said=["첫 요청"]).asked  # other questions need not wait


def test_a_method_without_a_random_group_left_as_it_is_is_refused():
    """Before/after, or the change for everyone: this version cannot design it."""
    refused = methods({}, {"label": "지난달과 이번 달 비교", "random_control": False})
    assert "'지난달과 이번 달 비교' has no randomly assigned group" in refused.result["error"]
    assert "전화한 쪽" not in refused.result["error"]


def test_the_number_of_questions_and_options_is_limited():
    many = UNIT | {"options": [*map(option, "가나다라마")]}

    assert offered(new_spec(), UNIT, CONTROL, mde("가", "나")).invalid_call
    assert offered(new_spec(), many).invalid_call
    assert offered(new_spec(), UNIT | {"options": [option("하나")]}).invalid_call


def test_mde_candidates_of_the_table_can_be_offered_but_not_recommended(known):
    rows = ["상대적으로 5% 오르면 충분해요", "상대적으로 10% 오르면 충분해요"]

    assert offered(known, mde(*rows)).result["ok"]
    refused = offered(known, mde(*rows, recommended=2)).result["error"]
    assert "do not recommend a value the user has not said" in refused
    assert offered(known, mde(*rows, recommended=2), said=["10%면 좋겠어"]).result["ok"]


def test_the_question_may_name_the_candidates_its_options_offer(known):
    rows = mde("상대적으로 5% 오르면", "상대적으로 10% 오르면")

    named = offered(known, rows | {"question": "표의 5%와 10% 중 어디부터 할 만한가요?"})
    assert named.result["ok"]
    for question in ("표의 5%와 20% 중?", "기준 30%가 33%가 되면?"):
        assert not offered(known, rows | {"question": question}).result["ok"], question


def test_the_codes_measurement_windows_can_be_offered_but_not_recommended():
    days = [f"배정 후 {days}일 동안 볼게요" for days in config.WINDOW_GRID_DAYS]
    for label in days:
        assert offered(new_spec(), mde(label, "잘 모르겠어요")).result["ok"], label

    assert offered(new_spec(), mde("30 days", "a 14-day window")).result["ok"]
    assert "did not say: 21" in offered(new_spec(), mde(days[0], "21일")).result["error"]
    assert "did not say: 30" in offered(new_spec(), mde(days[0], "30명")).result["error"]
    assert offered(new_spec(), mde("14일(2주)", "30일(1개월)")).result["ok"]
    for other in ("1주문 이상", "3달러 이상"):  # an order and a price, not a week and months
        assert not offered(new_spec(), mde(days[0], other)).result["ok"], other
    refused = offered(new_spec(), mde("14일(2주)", "3주 동안")).result["error"]
    assert "did not say: 3. You wrote '3주'." in refused  # where it is, or it comes back
    refused = offered(new_spec(), mde(*days[:3], recommended=3)).result["error"]
    assert "do not recommend a value" in refused


@pytest.mark.parametrize(
    "label",
    [
        "상대적으로 7% 오르면 충분해요",  # not a row of the table
        "10%p 오르면 충분해요",  # the table's rows are relative
        "10 % 포인트 오르면 충분해요",
        "10일 동안 오르면 충분해요",  # not a percentage
        "10% 오르고 10일 가면 충분해요",
    ],
)
def test_only_the_tables_own_percentages_are_candidates(known, label):
    outcome = offered(known, mde(label, "상대적으로 20% 오르면 충분해요"))

    assert "did not say" in outcome.result["error"]


def test_every_candidate_of_the_two_tables_is_allowed(known):
    for spec, grid in ((known, config.MDE_GRID_RELATIVE), (new_spec(), config.BASELINE_GRID)):
        for value in grid:
            label = f"{value * 100:g}%라고 볼게요"
            assert offered(spec, mde(label, "잘 모르겠어요")).result["ok"], label


def test_the_pick_can_be_quoted_as_evidence(known):
    picked = "상대적으로 10% 오르면 충분해요"
    items = [
        {"field": "mde", "value": 0.1, "evidence": "10%"},
        {"field": "mde_type", "value": "relative", "evidence": "상대적으로"},
    ]

    outcome = execute(known, "record_inputs", json.dumps({"items": items}), [picked])

    assert outcome.result["ok"] and outcome.spec.inputs.mde.value == 0.1


# --- the conversation loop -----------------------------------------------------------------


def test_the_turn_ends_with_the_options_and_the_pick_is_the_answer(spec_data):
    asks = call("offer_choices", **ASK)
    others = structure(spec_data).tool_calls
    first = Reply(text="무엇을 단위로 나눌까요?", tool_calls=(*others, *asks.tool_calls))
    fake = FakeLLMClient([first, text("알겠습니다.")])
    recorder = Recorder(inputs=["고객사 단위로 나눌게요"])

    converse(fake, new_spec(), REQUEST, recorder.session())

    assert [o.message for o in recorder.offered] == [ASK["message"]]
    assert recorder.said == ["알겠습니다."]  # the text beside the options asks the same thing
    assert recorder.saved  # the other tools of the reply ran
    sent = fake.requests[1]["messages"][-1]
    assert sent == {"role": "user", "content": "고객사 단위로 나눌게요"}


def test_refused_options_go_back_to_the_model_unseen():
    bad = call("offer_choices", message="저장했어요.", questions=[mde("7% 오르면", "9% 오르면")])
    fake = FakeLLMClient([bad, call("offer_choices", **ASK)])
    recorder = Recorder()

    converse(fake, new_spec(), REQUEST, recorder.session())

    assert len(recorder.offered) == 1
    assert "7, 9" in tool_results(fake)[0]["error"]


def test_text_beside_refused_options_is_not_taken_for_something_the_user_read():
    """The model once went on with "the question was already sent"."""
    bad = call("offer_choices", message="저장했어요.", questions=[mde("7% 오르면", "9% 오르면")])
    beside = Reply(text="얼마나 오르면 충분한가요?", tool_calls=bad.tool_calls)
    fake = FakeLLMClient([beside, call("offer_choices", **ASK)])
    recorder = Recorder()

    converse(fake, new_spec(), REQUEST, recorder.session())

    assert recorder.said == []
    asked, refused = fake.requests[1]["messages"][-2:]
    assert asked["content"] is None and asked["tool_calls"]
    assert "has seen nothing of this message" in refused["content"]


def test_the_confirmation_comes_before_options_of_the_same_reply(spec_data):
    both = calls(("offer_choices", ASK), ("finalize_design", {}))
    spec = design.recompute(ExperimentSpec.model_validate(spec_data | {"status": "draft"}))
    recorder = Recorder(confirm_answers=[None])

    result = converse(FakeLLMClient([both]), spec, "확정해 줘", recorder.session())

    assert result.ended == "confirmed" and recorder.offered == []


def test_options_in_another_writing_system_are_asked_for_again():
    foreign = copy.deepcopy(ASK)
    foreign["questions"][0]["options"][0]["good"] = "混ざりません"
    fake = FakeLLMClient([call("offer_choices", **foreign), call("offer_choices", **ASK)])
    recorder = Recorder()

    converse(fake, new_spec(), REQUEST, recorder.session())

    assert len(fake.requests) == 2 and len(recorder.offered) == 1
    assert "writing system" in fake.requests[1]["messages"][-1]["content"]


# --- the terminal, the files and the screen ------------------------------------------------


def test_options_are_numbered_through_both_questions():
    written = choices.written(OfferChoicesArgs(**ASK), "ko").splitlines()

    assert written[:7] == [
        "상황을 저장했어요.",
        "",
        "무엇을 단위로 나눌까요?",
        "1. 고객사 단위로 나눌게요 (추천)",
        "   - 고객사 단위로 나눌게요: 뜻",
        "   - 좋은 점: 섞이지 않아요.",
        "   - 아쉬운 점: 더 오래 걸려요.",
    ]
    assert "3. 지금처럼 둘게요 (추천)" in written


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("1 4", "고객사 단위로 나눌게요\n한 달 뒤에 보낼게요"),
        (" 2, 3 ", "사용자 단위로 나눌게요\n지금처럼 둘게요"),
        ("4", "한 달 뒤에 보낼게요"),
        ("5", None),  # no such option
        ("0", None),
        ("1 2", None),  # two options of one question
        ("2,000명", None),
        ("고객사로", None),
        ("", None),
    ],
)
def test_a_typed_number_stands_for_an_option(typed, expected):
    assert choices.picked(OfferChoicesArgs(**ASK), typed) == expected


def test_the_terminal_takes_a_number_and_records_the_words(tmp_path, monkeypatch, spec_data):
    fake = use_fake(
        monkeypatch, [structure(spec_data), call("offer_choices", **ASK), text("네."), text("네.")]
    )

    result, out = run(REQUEST, "--out", str(tmp_path), input="/show\n1 3\n1\n/quit\n")

    assert result.exit_code == 0, out
    assert "번호로 고르거나(예: 1 3) 직접 써 주세요." in out
    assert "고른 답: 고객사 단위로 나눌게요 / 지금처럼 둘게요" in out
    picked = "고객사 단위로 나눌게요\n지금처럼 둘게요"
    assert fake.requests[2]["messages"][-1]["content"] == picked
    assert fake.requests[3]["messages"][-1]["content"] == "1"  # nothing is offered any more
    folder = next(tmp_path.glob("*-signup-cta"))
    record = (folder / "conversation.md").read_text(encoding="utf-8")
    assert "1. 고객사 단위로 나눌게요 (추천)" in record and f"**나:** {picked}" in record

    earlier = conversation_log.load(folder)
    remembered = [m["content"] for m in earlier.messages if m["role"] == "assistant"]
    assert remembered[0] == choices.written(OfferChoicesArgs(**ASK), "ko")
    assert picked in earlier.said
    drawn = [e for e in cli_ui_design.history_events(folder, "ko") if e["type"] == "choices"]
    assert drawn[0]["questions"][0]["recommended"] == 1 and drawn[0]["earlier"]
    assert drawn[0]["html"] == "<p>상황을 저장했어요.</p>"
