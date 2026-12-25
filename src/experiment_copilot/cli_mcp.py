"""The `mcp` command and its tools (docs/IMPLEMENTATION_PLAN.md §4.7, D-80): designs made
from inside Claude Code or Codex, on the user's own subscription there.

The design tools are the conversation's own (agent/tools.py), with the same checks. What
differs is that this program does not hear the user: an AI assistant passes their words on.
Those words are recorded and shown as relayed, and only the user's own answer confirms a
design: in a form this program sends, or in a terminal. Every call reads the design from
disk, so changes made on the local screen count.
"""

import contextlib
import copy
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import Field, ValidationError

from experiment_copilot import (
    __version__,
    cli,
    cli_design,
    cli_ui_experiments,
    config,
    conversation_log,
    design,
    mcp_stdio,
    storage,
    text,
)
from experiment_copilot.agent import design_agent, prompts, tools
from experiment_copilot.agent.evidence import evidence_problem
from experiment_copilot.agent.tool_types import NoArgs, ToolArgs, invalid_arguments, state
from experiment_copilot.cli_design_files import DesignFiles, confirm_event, markdown_table
from experiment_copilot.cli_ui import FOLDER
from experiment_copilot.mcp_stdio import Tool, ToolError
from experiment_copilot.models import ExperimentSpec

HELP = cli.HELP
DESIGN_TOOLS = (
    "update_experiment",
    "set_metrics",
    "record_inputs",
    "mde_tradeoff",
    "feasibility",
)
EXPERIMENT = Field(description="The experiment's name, as start_design or list_experiments gave.")


class ExperimentArgs(ToolArgs):
    experiment: str = EXPERIMENT


class DesignArgs(ExperimentArgs):
    user_messages: list[str] = Field(
        [],
        description="Every message the user has written about the experiment since your last "
        "call, word for word and one item each. Never your own words, a summary or a "
        "translation.",
    )


class StartArgs(ToolArgs):
    request: str = Field(description="What the user wants to test, in their own words.")
    title: str = Field(description="A short title in the user's language.")
    slug: str = Field(
        description="Short English name for files: 3-40 characters of a-z, 0-9 and '-'."
    )


@cli.app.command(
    "mcp",
    help=HELP(
        "Let Claude Code or Codex design experiments with these tools (an MCP server they start)."
    ),
)
def mcp_command(
    out: Annotated[Path, typer.Option("--out", help=HELP("Folder with the experiments."))] = Path(
        "experiments"
    ),
) -> None:
    if sys.stdin.isatty():
        note = HELP("Claude Code or Codex starts this command itself; see the README. Ctrl+C ends.")
        typer.echo(note, err=True)
    server = mcp_stdio.Server(
        __version__, prompts.MCP_INSTRUCTIONS, sys.stdin.buffer, sys.stdout.buffer
    )
    server.tools = Experiments(out, server.ask).tools()
    with contextlib.redirect_stdout(sys.stderr):  # standard output carries only messages
        server.run()


class Experiments:
    """What the tools do, for the experiments in one folder."""

    def __init__(self, out: Path, ask) -> None:
        self.out = out
        self.ask = ask  # mcp_stdio.Server.ask: a form for the user, or None
        self._files: dict[str, DesignFiles] = {}  # one run in the log per experiment

    def tools(self) -> dict[str, Tool]:
        own = {
            "start_design": _tool(
                StartArgs,
                "Start a new experiment design from the user's request and save it as a "
                "draft. Returns the guide for the conversation: follow it.",
                self.start_design,
            ),
            "list_experiments": _tool(
                NoArgs,
                "The saved experiments: name, title, status and whether a report exists.",
                self.list_experiments,
                read_only=True,
            ),
            "open_design": _tool(
                ExperimentArgs,
                "A saved design with its conversation so far and the guide, to continue it.",
                self.open_design,
                read_only=True,
            ),
        }
        schemas = {s["function"]["name"]: s["function"] for s in tools.TOOL_SCHEMAS}
        shared = {name: self._design_tool(name, schemas[name]) for name in DESIGN_TOOLS}
        last = {
            "confirm_design": _tool(
                ExperimentArgs,
                "Ask the user to confirm the finished design. The program asks them itself, "
                "or returns a command they run; you cannot answer for them.",
                self.confirm_design,
            ),
            "read_report": _tool(
                ExperimentArgs,
                "The report of an analyzed experiment (aggregates only), to explain it.",
                self.read_report,
                read_only=True,
            ),
        }
        return own | shared | last

    def start_design(self, args: StartArgs) -> dict:
        request = args.request.strip()
        if not request:
            raise ToolError("request is empty. Ask the user what they want to test.")
        named = json.dumps({"title": args.title, "slug": args.slug})
        outcome = tools.execute(cli_design.new_spec(request), "update_experiment", named, [request])
        if outcome.result["rejected"]:
            raise ToolError(f"Not started. {outcome.result['rejected'][0]['reason']}")
        files = DesignFiles(self.out, None, text.language(request))
        files.relayed(request)
        with _saving(self.out):
            spec = files.save(outcome.spec)
        self._files[spec.id] = files
        return {
            "experiment": spec.id,
            "folder": str(files.spec_path.parent.resolve()),
            "guide": prompts.DESIGN_SYSTEM_PROMPT + prompts.MCP_GUIDE,
            **state(spec),
        }

    def list_experiments(self, _args: NoArgs) -> dict:
        found = cli_ui_experiments.listed(self.out, config.env_language())
        for item in found:
            item["report"] = (self.out / item["id"] / "report.md").is_file()
        return {"folder": str(self.out.resolve()), "experiments": found}

    def open_design(self, args: ExperimentArgs) -> dict:
        spec, path = self._load(args.experiment)
        earlier = conversation_log.load(path.parent)
        return {
            "experiment": path.parent.name,
            "design": design_agent.snapshot(spec),
            "conversation": [m for m in earlier.messages if m["role"] != "system"],
            "guide": prompts.DESIGN_SYSTEM_PROMPT + prompts.MCP_GUIDE,
            **state(spec),
        }

    def _design_tool(self, name: str, schema: dict) -> Tool:
        """One of the conversation's tools, for a named experiment and with the words the
        assistant passes on."""
        parameters = copy.deepcopy(schema["parameters"])
        parameters["properties"].pop("slug", None)  # fixed once the folder exists
        extra = DesignArgs.model_json_schema()["properties"]
        parameters["properties"] = extra | parameters["properties"]
        parameters["required"] = ["experiment", *parameters.get("required", [])]
        return Tool(schema["description"], parameters, lambda given: self._design(name, given))

    def _design(self, name: str, given: dict) -> dict:
        own = {key: value for key, value in given.items() if key in DesignArgs.model_fields}
        args = _checked(DesignArgs, own)
        rest = {key: value for key, value in given.items() if key not in own}
        spec, path = self._load(args.experiment)
        lang = text.language(spec.request)
        files = self._files.setdefault(path.parent.name, DesignFiles(self.out, path, lang))
        earlier = conversation_log.load(path.parent)
        heard = [*earlier.said, *earlier.relayed]
        with _saving(path.parent):
            for message in (m.strip() for m in args.user_messages):
                if message and message not in heard:
                    files.relayed(message)
                    heard.append(message)
            outcome = tools.execute(spec, name, json.dumps(rest), heard, slug_locked=True)
            if outcome.invalid_call:
                raise ToolError(outcome.result["error"])
            if outcome.spec != spec:
                if spec.status == "designed" and not args.user_messages:  # D-71
                    raise ToolError(design_agent.CONFIRMED_REFUSAL)
                marked = _marked(outcome.spec, spec, earlier.said, lang)
                files.save(design_agent.edited(marked))
            if outcome.shown is None:
                return outcome.result
            files.table(outcome.shown)
        return {**outcome.result, "show_user": markdown_table(outcome.shown).strip()}

    def confirm_design(self, args: ExperimentArgs) -> dict:
        spec, path = self._load(args.experiment)
        if spec.status == "designed":
            return {"ok": True, "confirmed": True, "note": "The user confirmed it already."}
        if any(issue.severity == "error" for issue in spec.validation):
            return {"ok": False, "error": "Fix the errors before confirming.", **state(spec)}
        lang = text.language(spec.request)
        t = text.translator(lang)
        stated = _stated_inputs(spec, lang)
        form = {
            "type": "object",
            "properties": {
                **{
                    f"input_{number}": {
                        "type": "boolean",
                        "title": t("{input}: {value}, right?", input=name, value=value),
                        "description": source,
                        "default": True,
                    }
                    for number, (name, value, source) in enumerate(stated, 1)
                },
                "confirm": {"type": "boolean", "title": t("Confirm this design?")},
                "change": {
                    "type": "string",
                    "title": t("What should change? (leave empty to confirm)"),
                },
            },
            "required": ["confirm"],
        }
        answer = self.ask(_question(spec, path, lang), form)
        if answer is None:  # no form, or it was closed: that is not the user's answer
            command = f'expcopilot validate "{path.resolve()}" --confirm'
            next_step = (
                "The user has not confirmed. Give them this command to run in their own "
                "terminal, where they check every number and answer; never run it yourself. "
                "They can also open the design on the local screen (expcopilot ui)."
            )
            return {"ok": False, "confirmed": False, "command": command, "next": next_step}

        files = self._files.setdefault(path.parent.name, DesignFiles(self.out, path, lang))
        wrote = str(answer.get("change") or "").strip()
        wrong = [
            name
            for number, (name, _, _) in enumerate(stated, 1)
            if answer.get(f"input_{number}") is False
        ]
        with _saving(path.parent):
            if self._load(args.experiment)[0] != spec:
                raise ToolError("The design changed while the user was asked. Ask again.")
            files.confirmation(spec)
            if answer.get("confirm") is not True or wrote or wrong:
                marked = [t("Not right: {names}.", names=", ".join(wrong))] if wrong else []
                files.answer(False, " ".join([*marked, wrote]).strip())
                return {
                    "ok": False,
                    "confirmed": False,
                    "user_wrote": wrote,
                    "not_right": wrong,  # ask the user for these
                }
            files.answer(True)
            now = datetime.now(UTC)
            files.save(design_agent.edited(spec, status="designed", confirmed_at=now))
            files.ended("confirmed")
        del self._files[path.parent.name]  # a later change starts a new run in the log
        return {"ok": True, "confirmed": True, "folder": str(path.parent.resolve())}

    def read_report(self, args: ExperimentArgs) -> dict:
        _, path = self._load(args.experiment)
        try:
            written = path.with_name("report.md").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ToolError(
                "Not analyzed yet. The user runs `expcopilot analyze RESULTS.csv --spec "
                f'"{path.resolve()}"` or uses the local screen (`expcopilot ui`).'
            ) from None
        except (OSError, UnicodeDecodeError) as error:
            raise ToolError(f"Cannot read the report: {error}") from None
        return {"experiment": path.parent.name, "report": written, "rules": prompts.REPORT_RULES}

    def _load(self, experiment: str) -> tuple[ExperimentSpec, Path]:
        path = self.out / experiment / "spec.json"
        if not FOLDER.fullmatch(experiment) or not path.is_file():
            raise ToolError(f"No experiment named '{experiment}'. Call list_experiments.")
        try:
            return design.recompute(storage.load_spec(path)), path
        except (OSError, ValueError) as error:
            raise ToolError(f"Cannot read {path}: {error}") from None


def _tool(args: type[ToolArgs], description: str, run, read_only: bool = False) -> Tool:
    def checked_run(given: dict) -> dict:
        return run(_checked(args, given))

    return Tool(description, args.model_json_schema(), checked_run, read_only)


def _checked(args: type[ToolArgs], given: dict):
    try:
        return args.model_validate(given)
    except ValidationError as error:
        raise ToolError(invalid_arguments(error)) from None


@contextlib.contextmanager
def _saving(folder: Path):
    try:
        yield
    except OSError as error:
        raise ToolError(f"Cannot save to {folder}: {cli._reason(error)}") from None


def _marked(
    spec: ExperimentSpec, before: ExperimentSpec, said: list[str], lang: str
) -> ExperimentSpec:
    """The new inputs that rest on relayed words say so (PROJECT_OVERVIEW.md §8.16); those
    the user also stated to this program directly need no mark."""
    values, old = spec.inputs.model_dump(), before.inputs.model_dump()
    groups = [(values, old)]
    groups += [(entry, old["guardrails"].get(n, {})) for n, entry in values["guardrails"].items()]
    for entries, earlier in groups:
        for field, entry in entries.items():
            if field == "guardrails" or entry is None or entry == earlier.get(field):
                continue
            quote = entry["evidence"]
            if quote and evidence_problem(field, entry["value"], quote, said) is not None:
                entry["evidence"] = text.tr(
                    lang, "Relayed by an AI assistant: {quote}", quote=quote
                )
    return spec.model_copy(update={"inputs": type(spec.inputs).model_validate(values)})


def _input_rows(spec: ExperimentSpec) -> list[tuple[str, str, str]]:
    """Every input as the confirmation screen has it: name, value, source with the quote."""
    columns = cli._design_inputs_table(spec).columns
    return list(zip(*(column.cells for column in columns), strict=True))


def _stated_inputs(spec: ExperimentSpec, lang: str) -> list[tuple[str, str, str]]:
    """The inputs that rest on the user's words: the form asks about each one."""
    sources = (text.tr(lang, "user"), text.tr(lang, "assumed"))
    return [row for row in _input_rows(spec) if row[2].startswith(sources)]


def _question(spec: ExperimentSpec, path: Path, lang: str) -> str:
    """What the user is asked to agree to: the confirmation card and every input with its
    source, all from the spec. Claude Code shows only the first three lines, so the plan,
    the warnings and where the whole design is come first (§4.7)."""
    t = text.translator(lang)
    card = confirm_event(spec, lang)
    *facts, plan = card["facts"]
    warnings = card["warnings"]
    lines = [
        plan,
        *(
            [t("Warnings ({n}): {all}", n=len(warnings), all=" ".join(warnings))]
            if warnings
            else []
        ),
        t("The whole design: {path}", path=path.with_name("design.md").resolve()),
        f"{spec.title} ({spec.id})",
        *facts,
        "",
        t("Design inputs") + ":",
        *(f"- {name}: {value} · {source}" for name, value, source in _input_rows(spec)),
    ]
    return "\n".join(lines)
