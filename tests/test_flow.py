"""The flow view and its next actions (docs/IMPLEMENTATION_PLAN.md §4.5, D-77): the stages
from the saved files, the buttons for every cause of a decision on hold, the same design as
a new experiment, and what a follow-up's model is told about the earlier experiment."""

import itertools
import json
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeLLMClient, call, text
from test_cli_ui import request, start, use_fake, wait
from test_design_agent import Recorder, new_spec, tool_results

from experiment_copilot import (
    cli_design_files,
    cli_ui_flow,
    config,
    conversation_log,
    decision,
    flow,
)
from experiment_copilot.agent import design_agent, prompts
from experiment_copilot.analysis_models import AnalysisResult, Check, Validity
from experiment_copilot.cli_ui import LocalServer
from experiment_copilot.design import recompute
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.text_ko import KO

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
NOW = datetime(2027, 1, 5, tzinfo=UTC)  # after every example's analysis


@pytest.fixture
def screen(tmp_path, monkeypatch):
    """A running Korean screen over tmp_path/experiments: (base url, out folder)."""
    monkeypatch.setattr(config, "UI_POLL_SECONDS", 5)
    out = tmp_path / "experiments"
    server = LocalServer(0, out, None, "ko")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", out
    server.shutdown()
    server.server_close()


def example(name: str, scenario: str) -> tuple[ExperimentSpec, AnalysisResult]:
    spec_text = (EXAMPLES / name / "spec.json").read_text(encoding="utf-8")
    result_text = (EXAMPLES / name / "output" / scenario / "analysis.json").read_text(
        encoding="utf-8"
    )
    spec = ExperimentSpec.model_validate_json(spec_text)
    return spec, AnalysisResult.model_validate_json(result_text)


def saved(folder: Path, spec: ExperimentSpec, result: AnalysisResult | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "spec.json").write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    if result is not None:
        (folder / "analysis.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return folder


def flow_of(tmp_path, spec, result=None, now=NOW, baseline=False) -> flow.Flow:
    return flow.flow(spec, saved(tmp_path / "exp", spec, result), now, baseline)


def states(found: flow.Flow) -> dict[str, str]:
    return {stage.key: stage.state for stage in found.stages}


def stage(found: flow.Flow, key: str) -> flow.Stage:
    return next(s for s in found.stages if s.key == key)


def confirmed(spec_data, when="2026-10-24T09:00:00+00:00") -> ExperimentSpec:
    data = spec_data | {"status": "designed", "confirmed_at": when}
    return recompute(ExperimentSpec.model_validate(data))


# --- the stages --------------------------------------------------------------------------


def test_a_draft_waits_for_its_design(tmp_path, spec_data):
    data = json.loads(json.dumps(spec_data))
    data["inputs"]["mde"] = None
    data["open_questions"] = ["Where is the assignment recorded?"]
    draft = recompute(ExperimentSpec.model_validate(data))

    found = flow_of(tmp_path, draft)
    with_baseline = flow_of(tmp_path, draft, baseline=True)

    assert states(found) == {
        "design": "open",
        "data": "waiting",
        "quality": "waiting",
        "validity": "waiting",
        "decision": "waiting",
    }
    assert found.focus == "design"
    assert stage(found, "design").lines == ["Missing inputs: MDE", "Open questions: 1"]
    assert found.actions == ["continue"] and with_baseline.actions == ["continue", "baseline"]
    assert found.next == [] and found.early == ""


def test_a_confirmed_design_waits_for_data_and_warns_before_its_duration(tmp_path, spec_data):
    spec = confirmed(spec_data)  # 21 days recommended
    passes = spec.confirmed_at + timedelta(days=21)

    early = flow_of(tmp_path, spec, now=passes - timedelta(minutes=1))
    later = flow_of(tmp_path, spec, now=passes)

    assert states(early)["design"] == "done" and early.focus == "data"
    data = stage(early, "data")
    assert data.state == "open" and data.label == "Waiting for data"
    assert data.lines == [
        "No results data received yet.",
        "The recommended duration (21 days) passes on 2026-11-14 09:00 UTC.",
    ]
    assert early.actions == ["analyze"]
    assert "has not passed yet; it passes on 2026-11-14 09:00 UTC" in early.early
    assert "(peeking)" in early.early
    assert later.early == ""


def test_data_received_but_not_analyzed(tmp_path, spec_data):
    spec = confirmed(spec_data)
    folder = saved(tmp_path / "exp", spec)
    (folder / "data").mkdir()
    (folder / "data" / "results.csv").write_text("user_id,variant\n", encoding="utf-8")

    data = stage(flow.flow(spec, folder, NOW), "data")

    assert data.label == "Received, not analyzed"
    assert data.lines == ["Latest file: data/results.csv"]


def test_an_analysis_from_before_the_last_confirmation_is_not_used(tmp_path):
    spec, result = example("signup", "improvement")
    reconfirmed = spec.model_copy(update={"confirmed_at": result.analyzed_at + timedelta(hours=1)})

    found = flow_of(tmp_path, reconfirmed, result)

    assert states(found)["quality"] == "waiting" and found.actions == ["analyze"]
    assert "The last analysis was made before this design was confirmed." in (
        stage(found, "data").lines
    )
    assert flow.current_analysis(reconfirmed, tmp_path / "exp") is None


def test_a_launch_candidate_in_korean(tmp_path):
    spec, result = example("trial_ko", "results")

    found = flow_of(tmp_path, spec, result)

    assert set(states(found).values()) == {"done"} and found.focus == "decision"
    decided = stage(found, "decision")
    assert decided.label == "출시 검토 후보 — 최종 결정은 사용자"
    assert decided.lines[0].startswith("`paid` 8.23% → 9.31% (+1.08%p, 95% 신뢰구간 +0.31%p")
    data = stage(found, "data")
    assert data.lines[0] == "파일: results.csv, 21,000행"
    assert "`A` 10,422 / 8,565 (122%)" in data.lines[1]
    # What the data showed, what the user said and what cannot be checked stay apart.
    validity = stage(found, "validity").lines
    assert validity[0].startswith("데이터로 확인: V01 통과, V02 통과")
    assert validity[1].startswith("사용자 답(진술로 기록): U02 예")
    assert validity[2] == "이 분석이 확인할 수 없음: N01, N02, N03, N04, N05, N06"
    assert found.next == result.decision.next_actions
    assert found.before_launch == result.decision.before_launch
    assert found.actions == ["before_launch", "dashboard", "follow_up"]
    assert found.report_anchor == "출시 전 확인 필요"


@pytest.mark.parametrize(
    ("scenario", "state", "actions"),
    [
        ("guardrail_worse", "blocked", ["report", "follow_up"]),
        ("no_effect", "neutral", ["report", "follow_up"]),
        ("improvement", "done", ["before_launch", "dashboard", "follow_up"]),
    ],
)
def test_each_decision_shows_as_its_own_state(tmp_path, scenario, state, actions):
    spec, result = example("signup", scenario)

    found = flow_of(tmp_path, spec, result)

    assert stage(found, "decision").state == state and found.actions == actions
    assert found.next == result.decision.next_actions  # as saved (§6.7.5)


def test_a_failed_quality_check_stops_at_the_data(tmp_path):
    spec, result = example("signup", "cross_assigned")

    found = flow_of(tmp_path, spec, result)

    assert found.focus == "quality" and found.actions == ["analyze"]
    assert stage(found, "quality").state == "blocked"
    assert stage(found, "quality").lines[0].startswith("Q06: ")
    assert stage(found, "validity").state == "waiting"
    assert stage(found, "decision").state == "hold" and stage(found, "decision").lines == []
    assert found.next == result.decision.next_actions


def test_an_invalid_and_an_incomplete_result(tmp_path):
    invalid = flow_of(tmp_path, *example("signup", "srm"))
    incomplete = flow_of(tmp_path, *example("signup", "under_sample"))

    assert stage(invalid, "validity").state == "blocked" and invalid.focus == "validity"
    assert invalid.actions == ["copy", "report", "reanalyze"]  # SRM, and short of the plan
    assert stage(incomplete, "validity").state == "partial"
    assert incomplete.actions == ["reanalyze"]
    assert any(line.startswith("V02: ") for line in stage(incomplete, "validity").lines)


def test_several_treatments_each_have_their_own_line(tmp_path):
    spec, result = example("buttons_abn", "one_harms")  # B harms, C is a candidate

    found = flow_of(tmp_path, spec, result)

    decided = stage(found, "decision")
    assert decided.state == "done" and decided.label == "Each treatment has its own decision"
    assert decided.lines[0] == "`B`: Launch not recommended"
    assert decided.lines[2].startswith("`C`: Candidate for launch review")
    assert found.actions == ["report", "before_launch", "dashboard", "follow_up"]
    assert all(line.startswith(("`B`: ", "`C`: ")) for line in found.next)
    assert found.before_launch and all(i.startswith("`C`: ") for i in found.before_launch)


def test_older_english_sentences_show_in_korean_when_the_table_has_them(tmp_path):
    spec, result = example("trial_ko", "results")
    english = "The experiment did not run as designed. Consider running it again."
    unknown = "A sentence no table has."
    held = result.decision.model_copy(
        update={"code": "HOLD", "before_launch": [], "next_actions": [english, unknown]}
    )

    found = flow_of(tmp_path, spec, result.model_copy(update={"decision": held}))

    assert found.next == [KO[english], unknown]


# --- every cause of a decision on hold gets its buttons (§4.5 table) -----------------------

CAUSES = ("srm", "user_no", "sample", "early", "period", "unknown", "not_testable")
CHECKS = {  # cause -> (code, kind, status, effect)
    "quality": ("Q06", "data", "fail", "invalid"),
    "srm": ("V01", "data", "fail", "invalid"),
    "user_no": ("U02", "user", "fail", "invalid"),
    "sample": ("V02", "data", "fail", "incomplete"),
    "early": ("V03", "data", "fail", "incomplete"),
    "period": ("V04", "data", "fail", "incomplete"),
    "unknown": ("U03", "user", "unknown", "incomplete"),
}
WAIT = {"sample", "early", "period", "unknown", "not_testable"}


def with_causes(spec, result, causes: set[str]) -> AnalysisResult:
    """The improvement example with these causes in its checks and the decision the rules
    give for them."""
    found = {c.code: c for c in result.validity.checks}
    for cause in causes & CHECKS.keys():
        code, kind, status, effect = CHECKS[cause]
        found[code] = Check(code=code, kind=kind, status=status, effect=effect, message=cause)
    checks = list(found.values())
    effects = {c.effect for c in checks}
    status = "invalid" if "invalid" in effects else "incomplete" if effects - {"none"} else "valid"
    validity = Validity(status=status, checks=checks)
    metrics = [] if "quality" in causes else result.metrics
    if "not_testable" in causes:
        metrics = [
            m.model_copy(update={"outcome": "not_testable"}) if m.role == "primary" else m
            for m in metrics
        ]
    decided = decision.decide(spec, validity, metrics)
    return result.model_copy(update={"validity": validity, "metrics": metrics, "decision": decided})


def test_every_combination_of_causes_gets_the_buttons_of_the_table(tmp_path):
    spec, result = example("signup", "improvement")
    folder = tmp_path / "exp"
    for quality, size in itertools.product((False, True), range(len(CAUSES) + 1)):
        for chosen in itertools.combinations(CAUSES, size):
            causes = set(chosen) | ({"quality"} if quality else set())
            held = with_causes(spec, result, causes)
            found = flow.flow(spec, saved(folder, spec, held), NOW)

            if not causes:
                assert found.actions == ["before_launch", "dashboard", "follow_up"]
                continue
            assert held.decision.code == "HOLD", causes
            if quality:
                expected = ["analyze"]
            else:
                wanted = {"copy", "report"} if causes & {"srm", "user_no"} else set()
                wanted |= {"reanalyze"} if causes & WAIT else set()
                expected = [a for a in flow.ACTIONS if a in wanted]
            assert found.actions == expected, causes
            assert found.next == held.decision.next_actions, causes
            first_open = next(s.key for s in found.stages if s.state != "done")
            assert found.focus == first_open


def test_a_guardrail_not_shown_within_its_margin_offers_a_rerun(tmp_path):
    spec, result = example("signup", "improvement")
    metrics = [
        m.model_copy(update={"margin": 0.001, "margin_type": "absolute", "non_inferior": False})
        if m.role == "guardrail"
        else m
        for m in result.metrics
    ]
    held = decision.decide(spec, result.validity, metrics)
    assert held.code == "HOLD"

    updated = result.model_copy(update={"metrics": metrics, "decision": held})
    found = flow_of(tmp_path, spec, updated)

    assert found.focus == "decision" and found.actions == ["copy", "report"]
    assert stage(found, "decision").lines == held.reasons  # the earlier stages are all done


# --- the same design as a new experiment ---------------------------------------------------


def trial_folder(out: Path) -> tuple[Path, ExperimentSpec]:
    """The free trial example as a screen experiment, with data, a query and an analysis."""
    spec, result = example("trial_ko", "results")
    folder = saved(out / spec.id, spec, result)
    for sub, name in (("data", "results.csv"), ("queries", "results.sql")):
        (folder / sub).mkdir()
        (folder / sub / name).write_text("x\n", encoding="utf-8")
    (folder / "report.md").write_text("# report\n", encoding="utf-8")
    return folder, spec


def test_the_copy_card_is_the_design_conversations_card(screen):
    base, out = screen
    _, spec = trial_folder(out)

    status, card = request(f"{base}/api/experiments/{spec.id}/copy")

    assert status == 200
    assert card["title"] == f"{spec.title} (재실험)"
    assert card["facts"] == cli_design_files.confirm_facts(spec, "ko")


def test_the_copy_is_confirmed_in_a_new_folder_with_the_design_alone(screen):
    base, out = screen
    folder, spec = trial_folder(out)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    status, made = request(f"{base}/api/experiments/{spec.id}/copy", {})

    assert status == 200
    today = datetime.now(UTC)
    assert re.fullmatch(r"\d{8}-free-trial-14d", made["id"])
    new = out / made["id"]
    copied = ExperimentSpec.model_validate_json((new / "spec.json").read_text(encoding="utf-8"))
    assert copied.status == "designed" and copied.title == f"{spec.title} (재실험)"
    assert abs(copied.confirmed_at - today) < timedelta(minutes=1)
    assert copied.created_at == copied.confirmed_at
    assert copied.plan == spec.plan and copied.inputs == spec.inputs
    assert sorted(p.name for p in new.iterdir()) == [
        "conversation.jsonl",
        "conversation.md",
        "design.md",
        "spec.json",
    ]
    log = conversation_log.load(new)
    assert [e["type"] for e in log.events] == ["start", "copied", "confirm", "answer", "ended"]
    assert log.events[1]["spec_id"] == spec.id and log.events[3]["confirmed"] is True
    assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == before

    _, shown = request(f"{base}/api/experiments/{made['id']}")
    assert shown["flow"]["focus"] == "data" and shown["flow"]["actions"] == ["analyze"]
    notes = [e["text"] for e in shown["conversation_events"] if e["type"] == "note"]
    assert f"`{spec.id}`에서 설계를 복사했습니다." in notes

    # A copy of the copy keeps one suffix and gets the next folder name.
    _, again = request(f"{base}/api/experiments/{made['id']}/copy", {})
    assert again["id"] == f"{made['id']}-2"
    title = json.loads((out / again["id"] / "spec.json").read_text(encoding="utf-8"))["title"]
    assert title == f"{spec.title} (재실험)"


def test_only_a_confirmable_design_is_copied(screen, spec_data):
    base, out = screen
    saved(out / "draft", recompute(ExperimentSpec.model_validate(spec_data)))
    broken = confirmed(spec_data).model_dump(mode="json")
    broken["inputs"]["baseline_rate"]["value"] = 1.5  # out of range by today's checks
    (out / "broken").mkdir()
    (out / "broken" / "spec.json").write_text(json.dumps(broken), encoding="utf-8")

    draft_status, draft = request(f"{base}/api/experiments/draft/copy", {})
    broken_status, refused = request(f"{base}/api/experiments/broken/copy")

    assert draft_status == 409 and "Only a confirmed design" in draft["error"]
    assert broken_status == 409 and "D005" in refused["error"]
    assert sorted(p.name for p in out.iterdir()) == ["broken", "draft"]


def test_no_copy_while_its_conversation_runs(screen, monkeypatch):
    base, out = screen
    _, spec = trial_folder(out)
    use_fake(monkeypatch, [text("무엇을 바꿀까요?")])
    cid = start(base, spec_id=spec.id)
    _, waiting, _ = wait(base, cid)
    assert waiting == "message"

    status, _ = request(f"{base}/api/experiments/{spec.id}/copy", {})

    assert status == 409
    request(f"{base}/api/conversations/{cid}/stop", {})


# --- a follow-up ---------------------------------------------------------------------------


def test_a_follow_up_sends_the_earlier_design_and_aggregate_results(tmp_path):
    folder, spec = trial_folder(tmp_path)
    result = flow.current_analysis(spec, folder)

    event = cli_ui_flow.follow_up(folder / "spec.json", spec)

    assert event["type"] == "follows" and event["spec_id"] == spec.id
    content = event["content"]
    assert content.startswith(prompts.FOLLOW_UP_NOTE.split("{title}")[0])
    sent = json.loads(content.split("\n\n")[-1])
    assert sent["design"] == design_agent.snapshot(spec)
    assert sent["results"]["decision"]["code"] == "LAUNCH_CANDIDATE"
    assert set(sent["results"]) == {"planned", "srm", "results", "validity", "decision"}
    # No raw rows, ids, input file or column names in the results.
    shown = json.dumps(sent["results"], ensure_ascii=False)
    for absent in ("u000001", result.input.path, result.input.sha256, "user_col", "column"):
        assert absent not in shown


def test_a_draft_follow_up_has_no_results(tmp_path, spec_data):
    draft = recompute(ExperimentSpec.model_validate(spec_data))
    folder = saved(tmp_path / "draft", draft)

    event = cli_ui_flow.follow_up(folder / "spec.json", draft)

    assert json.loads(event["content"].split("\n\n")[-1])["results"] is None


def test_the_earlier_experiments_words_are_not_evidence(tmp_path):
    folder, spec = trial_folder(tmp_path)
    event = cli_ui_flow.follow_up(folder / "spec.json", spec)
    quoted = spec.inputs.baseline_rate.evidence  # the user's words, in the earlier conversation
    assert quoted in event["content"]
    fabricated = call(
        "record_inputs", items=[{"field": "baseline_rate", "value": 0.08, "evidence": quoted}]
    )
    fake = FakeLLMClient([fabricated, text("기준 전환율을 알려 주세요.")])
    earlier = [{"role": "system", "content": event["content"]}]

    result = design_agent.run(
        fake, new_spec(), "후속 실험을 해 보자", Recorder().session(), earlier=earlier
    )

    assert result.spec.inputs.baseline_rate is None
    assert tool_results(fake)[-1]["rejected"][0]["field"] == "baseline_rate"


def test_the_screen_starts_a_follow_up_and_a_resumed_run_gets_it_again(screen, monkeypatch):
    base, out = screen
    _, spec = trial_folder(out)
    named = call("update_experiment", title="체험 기간 후속", slug="trial-follow-up")
    fake = use_fake(monkeypatch, [named, text("무엇이 궁금하세요?")])

    cid = start(base, request="체험 기간 실험의 후속을 설계하고 싶어", follows=spec.id)
    events, waiting, _ = wait(base, cid)
    request(f"{base}/api/conversations/{cid}/stop", {})

    assert waiting == "message"
    assert events[0]["type"] == "note" and f"이전 실험 `{spec.id}`" in events[0]["text"]
    first = fake.requests[0]["messages"]
    sent = cli_ui_flow.follow_up(out / spec.id / "spec.json", spec)["content"]
    assert first[2] == {"role": "system", "content": sent}
    assert first[3] == {"role": "user", "content": "체험 기간 실험의 후속을 설계하고 싶어"}
    assert prompts.DESIGN_SYSTEM_PROMPT.count("from an earlier experiment you were shown") == 1

    new = next(out.glob("*-trial-follow-up"))
    log = conversation_log.load(new)
    assert [e["type"] for e in log.events][:3] == ["start", "follows", "user"]
    assert log.messages[0] == {"role": "system", "content": sent}
    record = (new / "conversation.md").read_text(encoding="utf-8")
    assert "설계와 결과 요약을 이 대화와 함께 AI에 보냈습니다." in record

    status, missing = request(f"{base}/api/conversations", {"request": "x", "follows": "nope"})
    assert status == 404
