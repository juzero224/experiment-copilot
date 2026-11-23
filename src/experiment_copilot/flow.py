"""The flow view of the local screen (docs/IMPLEMENTATION_PLAN.md §4.5, D-77).

Where an experiment stands in five stages (design, data, quality checks, validity,
decision), read from spec.json, analysis.json and the data folder, and the buttons the
screen offers next. Nothing is computed or decided here: the stages restate the saved
files, the next-action sentences are the saved ones (§6.7.5), and which buttons appear is
a fixed rule on the saved state (§4.5), never the model's choice.
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from experiment_copilot import checks, design, fetch, history, report, text
from experiment_copilot.analysis_models import AnalysisResult, Check, MetricResult
from experiment_copilot.analysis_report import DATA_STATUS, USER_STATUS
from experiment_copilot.decision import DECISION_LABELS, by_treatment
from experiment_copilot.models import ExperimentSpec
from experiment_copilot.report_results import primary_line
from experiment_copilot.text_ko import KO

# §4.5: how each decision shows in the decision stage.
DECISION_STATE = {
    "HOLD": "hold",
    "LAUNCH_CANDIDATE": "done",
    "DO_NOT_LAUNCH": "blocked",
    "NO_CLEAR_BENEFIT": "neutral",
}
# §4.5: every button in the order the screen shows them; the first one found leads.
ACTIONS = (
    "continue",
    "baseline",
    "analyze",
    "copy",
    "report",
    "reanalyze",
    "before_launch",
    "dashboard",
    "follow_up",
)
WAIT_CHECKS = {"V02", "V03", "V04"}  # keep running, then analyze again (§6.7.5)


@dataclass(frozen=True)
class Stage:
    key: str  # design, data, quality, validity or decision
    state: str  # done, open, blocked, partial, waiting, hold or neutral (§4.5)
    label: str
    lines: list[str]


@dataclass(frozen=True)
class Flow:
    stages: list[Stage]
    focus: str  # the stage the screen opens: the first one not done, else the decision
    next: list[str]  # the saved next actions (§6.7.5)
    before_launch: list[str]
    actions: list[str]  # button ids (§4.5)
    early: str  # the peeking warning while the recommended duration has not passed, or ""
    report_anchor: str  # the check-before-launch heading in the report, or ""

    def as_json(self) -> dict:
        return asdict(self)


def flow(spec: ExperimentSpec, folder: Path, now: datetime, baseline: bool = False) -> Flow:
    """The flow of the experiment in `folder`. `baseline` is whether its draft can take a
    baseline from past data (the screen's own rule, D-57)."""
    lang = text.language(spec.request)
    t = text.translator(lang)
    confirmed = spec.status == "designed" and spec.plan is not None
    saved = _saved(folder / history.LATEST) if confirmed else None
    result = current_analysis(spec, folder)
    stale = saved is not None and result is None

    stages = [_design(spec, lang)]
    if not confirmed:
        stages += [_waiting(key, t) for key in ("data", "quality", "validity", "decision")]
    elif result is None:
        stages.append(_no_data(spec, folder, stale, lang))
        stages += [_waiting(key, t) for key in ("quality", "validity", "decision")]
    else:
        stages += [_data(spec, result, lang), *_checks(result, lang), _decision(result, lang)]

    focus = next((s.key for s in stages if s.state != "done"), "decision")
    actions = _actions(spec, result, baseline)
    early = ""
    if {"analyze", "reanalyze"} & set(actions) and checks.too_early(spec, now):
        early = t(
            "The recommended duration ({days} days from the confirmation) has not passed "
            "yet; it passes on {when}. Do not draw conclusions from results seen before then "
            "(peeking).",
            days=_days(spec),
            when=report.timestamp(_passes(spec), lang),
        )
    return Flow(
        stages=stages,
        focus=focus,
        next=[_saved_text(s, lang) for s in _next(result)] if result else [],
        before_launch=[_saved_text(s, lang) for s in _before_launch(result)] if result else [],
        actions=actions,
        early=early,
        report_anchor=t("Check before launch") if "before_launch" in actions else "",
    )


# --- stages --------------------------------------------------------------------------


def _design(spec: ExperimentSpec, lang: str) -> Stage:
    t = text.translator(lang)
    plan = spec.plan
    if spec.status == "designed" and plan is not None:
        days = t(", {days} days recommended", days=plan.recommended_days)
        groups = report.planned_groups(spec, plan.n_control, plan.n_treatment, lang)
        lines = [
            t("Confirmed {when}.", when=report.timestamp(spec.confirmed_at, lang)),
            t("Plan: {groups}{days}", groups=groups, days=days if plan.recommended_days else ""),
        ]
        return Stage("design", "done", t("designed"), lines)
    missing = design.missing_inputs(spec.inputs, design.primary_metric(spec))
    # D004 (an input is missing) says again what the first line lists.
    errors = [i for i in spec.validation if i.severity == "error" and i.code != "D004"]
    lines = []
    if missing:
        names = ", ".join(t(design.MISSING_LABELS[name]) for name in missing)
        lines.append(t("Missing inputs: {names}", names=names))
    lines += [f"{i.code}: {i.message}" for i in errors]
    if spec.open_questions:
        lines.append(t("Open questions: {n}", n=len(spec.open_questions)))
    if not missing and not errors:
        lines.append(t("Every input is in. Confirm the design in its conversation."))
    return Stage("design", "open", t("draft"), lines)


def _waiting(key: str, t) -> Stage:
    return Stage(key, "waiting", t("Not yet"), [])


def _no_data(spec: ExperimentSpec, folder: Path, stale: bool, lang: str) -> Stage:
    """A confirmed design without an analysis: the newest copy in data/, or nothing yet."""
    t = text.translator(lang)
    lines = []
    if stale:
        lines.append(t("The last analysis was made before this design was confirmed."))
    copies = sorted(
        (p for p in (folder / fetch.DATA_FOLDER).glob("*.csv") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    if copies:
        lines.insert(0, t("Latest file: {file}", file=f"{fetch.DATA_FOLDER}/{copies[-1].name}"))
        return Stage("data", "open", t("Received, not analyzed"), lines)
    lines.insert(0, t("No results data received yet."))
    if spec.confirmed_at is not None:
        lines.append(
            t(
                "The recommended duration ({days} days) passes on {when}.",
                days=_days(spec),
                when=report.timestamp(_passes(spec), lang),
            )
        )
    return Stage("data", "open", t("Waiting for data"), lines)


def _data(spec: ExperimentSpec, result: AnalysisResult, lang: str) -> Stage:
    t = text.translator(lang)
    info = result.input
    lines = [
        t("File: {file}, {rows} rows", file=Path(info.path).name, rows=report.count(info.rows))
    ]
    if info.query is not None:
        when = report.timestamp(info.query.fetched_at, lang)
        lines.append(t("Fetched from the database {when}.", when=when))
    if result.srm is not None:
        groups = []
        for key, units in result.srm.observed.items():
            planned = result.planned["n_control" if key == spec.control_key() else "n_treatment"]
            share = f" ({units / planned:.0%})" if planned else ""
            groups.append(f"`{key}` {report.count(units)} / {report.count(planned)}{share}")
        lines.append(t("Units per group, of the plan: {groups}", groups=" · ".join(groups)))
    lines.append(t("Analyzed {when}.", when=report.timestamp(result.analyzed_at, lang)))
    return Stage("data", "done", t("Received"), lines)


def _checks(result: AnalysisResult, lang: str) -> list[Stage]:
    """The quality checks (Q) and the validity of the rest: data checks, the user's
    answers and what cannot be checked, never mixed (CLAUDE.md rule 6)."""
    t = text.translator(lang)
    quality = [c for c in result.validity.checks if c.code.startswith("Q")]
    failed = [c for c in quality if c.status == "fail"]
    if failed:
        lines = [f"{c.code}: {_saved_text(c.message, lang)}" for c in failed]
        not_checked = [t("Not checked because a data quality check failed.")]
        return [
            Stage("quality", "blocked", t("failed"), lines),
            Stage("validity", "waiting", t("Not checked"), not_checked),
        ]
    passed = sum(c.status == "pass" for c in quality)
    lines = [t("Data quality checks passed: {n}", n=passed)]
    if passed < len(quality):
        lines.append(t("Not run (totals cannot show them): {n}", n=len(quality) - passed))
    rest = [c for c in result.validity.checks if not c.code.startswith("Q")]
    by_kind = {kind: [c for c in rest if c.kind == kind] for kind in ("data", "user")}
    shown = []
    if by_kind["data"]:
        items = _items(by_kind["data"], DATA_STATUS, "not run", t)
        shown.append(t("Checked with data: {items}", items=items))
    if by_kind["user"]:
        items = _items(by_kind["user"], USER_STATUS, "not asked", t)
        shown.append(t("Your answers, recorded as statements: {items}", items=items))
    unverifiable = [c.code for c in rest if c.kind == "unverifiable"]
    if unverifiable:
        shown.append(t("This analysis cannot check: {codes}", codes=", ".join(unverifiable)))
    open_ = [c for c in rest if c.status in ("fail", "unknown")]
    shown += [f"{c.code}: {_saved_text(c.message, lang)}" for c in open_]
    status = result.validity.status
    state = {"valid": "done", "incomplete": "partial", "invalid": "blocked"}[status]
    return [
        Stage("quality", "done", t("passed"), lines),
        Stage("validity", state, t(status), shown),
    ]


def _items(found: list[Check], words: dict[str, str], other: str, t) -> str:
    return ", ".join(f"{c.code} {t(words.get(c.status, other))}" for c in found)


def _decision(result: AnalysisResult, lang: str) -> Stage:
    t = text.translator(lang)
    pairs = by_treatment(result)
    codes = {d.code for _, d in pairs}
    lines = []
    for key, decided in pairs:
        if key is not None:
            lines.append(f"`{key}`: {t(DECISION_LABELS[decided.code])}")
        if decided.code != "HOLD":
            lines.append(primary_line(_primary(result, key), lang))
        elif result.validity.status == "valid":  # the earlier stages do not say why
            lines += [_saved_text(reason, lang) for reason in decided.reasons]
    if len(pairs) == 1:
        (code,) = codes
        return Stage("decision", DECISION_STATE[code], t(DECISION_LABELS[code]), lines)
    if codes == {"HOLD"}:
        return Stage("decision", "hold", t(DECISION_LABELS["HOLD"]), lines)
    return Stage("decision", "done", t("Each treatment has its own decision"), lines)


def _primary(result: AnalysisResult, key: str | None) -> MetricResult | None:
    return next(
        (
            m
            for m in result.metrics
            if m.role == "primary" and (key is None or m.treatment.variant == key)
        ),
        None,
    )


# --- what to do next -----------------------------------------------------------------


def _next(result: AnalysisResult) -> list[str]:
    """The saved next actions; with several treatments that differ, each names its own."""
    pairs = by_treatment(result)
    if all(d.next_actions == pairs[0][1].next_actions for _, d in pairs):
        return list(pairs[0][1].next_actions)
    return [f"`{key}`: {sentence}" for key, d in pairs for sentence in d.next_actions]


def _before_launch(result: AnalysisResult) -> list[str]:
    pairs = by_treatment(result)
    return [
        f"`{key}`: {item}" if key is not None else item
        for key, d in pairs
        if d.code == "LAUNCH_CANDIDATE"
        for item in d.before_launch
    ]


def _actions(spec: ExperimentSpec, result: AnalysisResult | None, baseline: bool) -> list[str]:
    """The buttons, by the §4.5 table; a decision on hold gets them for each cause."""
    if spec.status != "designed" or spec.plan is None:
        return ["continue", "baseline"] if baseline else ["continue"]
    if result is None:
        return ["analyze"]
    found = result.validity.checks
    failed = {c.code for c in found if c.status == "fail"}
    if any(code.startswith("Q") for code in failed):
        return ["analyze"]
    wanted: set[str] = set()
    for key, decided in by_treatment(result):
        if decided.code == "LAUNCH_CANDIDATE":
            wanted |= {"before_launch", "dashboard", "follow_up"}
        elif decided.code != "HOLD":
            wanted |= {"report", "follow_up"}
        else:
            primary = _primary(result, key)
            wait = bool(failed & WAIT_CHECKS) or any(c.status == "unknown" for c in found)
            wait = wait or (primary is not None and primary.outcome == "not_testable")
            rerun = "V01" in failed or any(c.kind == "user" and c.status == "fail" for c in found)
            # A valid result on hold with a testable primary is rule 3: a guardrail's
            # non-inferiority was not shown (§6.7.3, D-63).
            if rerun or (result.validity.status == "valid" and not wait):
                wanted |= {"copy", "report"}
            if wait:
                wanted.add("reanalyze")
    return [action for action in ACTIONS if action in wanted]


# --- reading -------------------------------------------------------------------------


def current_analysis(spec: ExperimentSpec, folder: Path) -> AnalysisResult | None:
    """The saved analysis of the design as it is now: None for a draft, before any
    analysis, when it cannot be read, or when it was made before the design was last
    confirmed (for an earlier version of it)."""
    if spec.status != "designed" or spec.plan is None:
        return None
    result = _saved(folder / history.LATEST)
    if result is None or (spec.confirmed_at is not None and result.analyzed_at < spec.confirmed_at):
        return None
    return result


def _saved(path: Path) -> AnalysisResult | None:
    """The saved analysis, or None when there is none or it cannot be read."""
    try:
        return AnalysisResult.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None


def _saved_text(sentence: str, lang: str) -> str:
    """A sentence as analysis.json saved it. Analyses from before Korean output (D-41)
    saved English; for a Korean request the fixed table gives the Korean the code writes
    now, and anything not in it is shown as saved."""
    return KO.get(sentence, sentence) if lang == "ko" else sentence


def _days(spec: ExperimentSpec) -> int:
    return checks.duration_days(spec.plan.recommended_days if spec.plan else None)


def _passes(spec: ExperimentSpec) -> datetime:
    """When the recommended duration since the confirmation has passed (V03's rule)."""
    return spec.confirmed_at + timedelta(days=_days(spec))
