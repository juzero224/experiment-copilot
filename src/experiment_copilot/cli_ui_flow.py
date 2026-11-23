"""The flow view's API (docs/IMPLEMENTATION_PLAN.md §4.5, D-77): an experiment's flow, a
new experiment with the same confirmed design, and what the model of a follow-up design
conversation is told about the earlier experiment.

Nothing is computed or decided here. A copy is made only after the user confirms the same
confirmation card the design conversation shows, and it holds the design alone: never the
earlier data, queries or analyses. A follow-up's model gets the earlier design as the
design conversation sends it and the aggregate results the interpretation already gets:
no raw rows, ids or column names (CLAUDE.md rule 9).
"""

import json
import re
from datetime import UTC, datetime
from http import HTTPStatus
from pathlib import Path

from experiment_copilot import cli_design_files, design, flow, text
from experiment_copilot.agent import design_agent, interpret, prompts
from experiment_copilot.cli_ui_design import ApiError
from experiment_copilot.models import ExperimentSpec

DATED = re.compile(r"\d{8}-")  # an id starts with the day the design was begun
RESULT_KEYS = ("planned", "srm", "results", "validity", "decision", "decisions")


def view(spec_path: Path, spec: ExperimentSpec, baseline: bool) -> dict:
    """The experiment's flow as the screen draws it."""
    return flow.flow(spec, spec_path.parent, datetime.now(UTC), baseline).as_json()


# --- the same design again -----------------------------------------------------------------


def copy_card(spec: ExperimentSpec) -> dict:
    """What the user confirms before the copy is made: the design conversation's card, in
    the request's language like the rest of the experiment's text (D-41)."""
    lang = text.language(spec.request)
    proposed = _copy_of(spec, datetime.now(UTC), lang)
    card = cli_design_files.confirm_event(proposed, lang)
    return {"title": proposed.title, "facts": card["facts"], "warnings": card["warnings"]}


def copy(out: Path, spec: ExperimentSpec) -> dict:
    """The confirmed copy in a new folder, with a record of where it came from and of its
    confirmation; nothing else of the earlier experiment is copied."""
    lang = text.language(spec.request)
    files = cli_design_files.DesignFiles(out, None, lang)
    saved = files.save(_copy_of(spec, datetime.now(UTC), lang))
    files.copied(spec.id)
    files.confirmation(saved)
    files.answer(True)
    files.ended("confirmed")
    return {"id": saved.id}


def _copy_of(spec: ExperimentSpec, now: datetime, lang: str) -> ExperimentSpec:
    if spec.status != "designed" or spec.plan is None:
        raise ApiError(
            HTTPStatus.CONFLICT, text.tr(lang, "Only a confirmed design can be run again.")
        )
    suffix = text.tr(lang, "(rerun)")
    title = spec.title if spec.title.endswith(suffix) else f"{spec.title} {suffix}"
    name = spec.id[len("YYYYMMDD-") :] if DATED.match(spec.id) else spec.id
    copied = spec.model_copy(
        update={
            "id": f"{now:%Y%m%d}-{name}",  # DesignFiles adds -2, -3 … when it is taken
            "title": title,
            "status": "designed",
            "created_at": now,
            "updated_at": now,
            "confirmed_at": now,
        }
    )
    copied = design.recompute(copied)
    errors = [i.code for i in copied.validation if i.severity == "error"]
    if errors:  # today's checks would not let this design be confirmed (§7)
        raise ApiError(
            HTTPStatus.CONFLICT,
            text.tr(
                lang,
                "This design cannot be confirmed as it is ({codes}). Continue the design to "
                "fix it first.",
                codes=", ".join(errors),
            ),
        )
    return copied


# --- a follow-up -------------------------------------------------------------------------


def follow_up(spec_path: Path, spec: ExperimentSpec) -> dict:
    """The `follows` event of a follow-up design (§3.5): the earlier experiment as the new
    conversation's model gets it, its design and, once analyzed, its aggregate results."""
    sent: dict = {"design": design_agent.snapshot(spec), "results": None}
    result = flow.current_analysis(spec, spec_path.parent)
    if result is not None:
        shown = interpret.payload(result, spec)
        sent["results"] = {key: shown[key] for key in RESULT_KEYS if key in shown}
    content = prompts.FOLLOW_UP_NOTE.format(
        title=spec.title, earlier=json.dumps(sent, ensure_ascii=False)
    )
    return {"type": "follows", "spec_id": spec.id, "title": spec.title, "content": content}
