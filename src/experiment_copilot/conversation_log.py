"""The design conversation's event log, conversation.jsonl (docs/IMPLEMENTATION_PLAN.md
§3.5, §5.1, D-70).

cli_design_files.DesignFiles appends one JSON object per event beside conversation.md. When a
saved design is continued, `load` reads it back: the events for the screen to draw again,
the earlier messages for the model (the most recent RESUME_MAX_CHARS characters), and the
user's earlier messages, which can be quoted as evidence (§5.3). Runs recorded before the
log existed are only in conversation.md; that part is sent as a record for reference, and
the user's words in it are not evidence, since they cannot be told apart exactly. The
screen still draws it as a conversation (`record_entries`), for reading only.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from experiment_copilot import config, text

FILE = "conversation.jsonl"
RECORD = "conversation.md"
# What design_agent sends for a declined confirmation, and the commands it answers itself
# without sending them to the model.
REJECTED = "I am not confirming the design yet. {reason}"
COMMANDS = ("/quit", "/show")
# A run's heading in conversation.md, as DesignFiles writes it.
RUN_HEADING = re.compile(r"^## \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC$", re.MULTILINE)
# How DesignFiles starts each entry of conversation.md, in either language: the speakers,
# and the lines between messages (computed tables, the confirmation screen and its answer,
# a pause, the ending).
SPEAKERS = {f"**{text.tr(lang, 'You')}:** ": "user" for lang in ("en", "ko")}
SPEAKERS |= {
    f"**{text.tr(lang, 'You (relayed by an AI assistant)')}:** ": "relayed" for lang in ("en", "ko")
}
SPEAKERS["**Copilot:** "] = "copilot"
MARKERS = tuple(
    "*" + phrase
    for lang in ("en", "ko")
    for phrase in (
        text.tr(lang, "Confirm this design?"),
        text.tr(lang, "The design as shown for confirmation:"),
        text.tr(lang, "Paused. The design so far:"),
        text.tr(lang, "Computed by code: sample size and duration").split(":")[0] + ":",
        text.tr(lang, "\n*Ended: {ending}.*\n", ending="").strip("\n*").split(":")[0] + ":",
    )
)
EARLIER_NOTE = (
    "The messages above are the earlier conversation about this design. The design JSON is "
    "current: where they differ, the design wins."
)
RECORD_NOTE = (
    "The end of the record of earlier conversations about this design, for reference only. "
    "The design JSON is current: where they differ, the design wins. Words in this record "
    "cannot be quoted as evidence; ask the user again for any number to record.\n\n{record}"
)

# The user's words an AI assistant passed on over MCP (D-80), as the model reads them.
RELAYED = "[An AI assistant passed this on as the user's words] {words}"
RELAYED_NOTE = (
    "Messages above that an AI assistant passed on were not typed by the user here, so they "
    "cannot be quoted as evidence; ask the user again for any number to record."
)


@dataclass(frozen=True)
class Earlier:
    """The earlier conversation of a saved design; empty when there is none."""

    events: list[dict] = field(default_factory=list)  # logged events, oldest first
    record: str = ""  # conversation.md up to the first logged run
    messages: list[dict] = field(default_factory=list)  # for the model, before its notes
    said: list[str] = field(default_factory=list)  # logged user messages, quotable (§5.3)
    relayed: list[str] = field(default_factory=list)  # passed on over MCP; quotable there (D-80)

    def message_count(self) -> int:
        """The user and Copilot messages the model gets, without the notes."""
        return sum(1 for m in self.messages if m["role"] != "system")


def load(folder: Path) -> Earlier:
    """The earlier conversation in an experiment folder. A log that cannot be read is left
    out, and conversation.md stands for all of it."""
    events = _events(folder / FILE)
    record = _unlogged(_read(folder / RECORD), sum(e["type"] == "start" for e in events))
    turns = [message for event in events if (message := _message(event))]
    users = [e for e in events if e["type"] == "user" and _message(e)]
    said = [str(e["text"]) for e in users if not e.get("relayed")]
    relayed = [str(e["text"]) for e in users if e.get("relayed")]
    said += [str(e["reason"]) for e in events if e["type"] == "answer" and e.get("reason")]

    budget, kept = config.RESUME_MAX_CHARS, []
    for message in reversed(turns):  # the most recent first, whole messages only
        if len(message["content"]) > budget:
            break
        budget -= len(message["content"])
        kept.insert(0, message)
    messages = []
    if record.strip() and budget > 0:
        messages.append({"role": "system", "content": RECORD_NOTE.format(record=record[-budget:])})
    messages += kept
    if kept:
        messages.append({"role": "system", "content": EARLIER_NOTE})
    if relayed:
        messages.append({"role": "system", "content": RELAYED_NOTE})
    return Earlier(events=events, record=record, messages=messages, said=said, relayed=relayed)


def record_entries(record: str) -> list[dict]:
    """conversation.md read back for the screen only (§4.5): each run's start, the user's
    and Copilot's messages, single lines (an answer, the ending) and blocks (a computed
    table, the confirmation screen) in Markdown. Text before the first run is left out."""
    entries: list[dict] = []
    current: dict | None = None
    for line in record.splitlines():
        if RUN_HEADING.match(line):
            entries.append({"type": "start", "at": line.removeprefix("## ").removesuffix(" UTC")})
            current = None
            continue
        speaker = next((s for s in SPEAKERS if line.startswith(s)), None)
        if speaker or line.startswith(MARKERS):
            kind = SPEAKERS[speaker] if speaker else "marker"
            current = {"type": kind, "lines": [line.removeprefix(speaker or "")]}
            entries.append(current)
        elif current is not None:
            current["lines"].append(line)
    return [_entry(entry) for entry in entries]


def _entry(entry: dict) -> dict:
    if entry["type"] == "start":
        return entry
    written = "\n".join(entry["lines"]).strip()
    if entry["type"] == "relayed":
        return {"type": "user", "relayed": True, "text": written}
    if entry["type"] != "marker":
        return {"type": entry["type"], "text": written}
    if "\n" not in written:  # "*Confirm this design?* yes", "*Ended: confirmed.*"
        return {"type": "line", "text": written.replace("*", "")}
    return {"type": "block", "markdown": written}


def _events(path: Path) -> list[dict]:
    """The logged events, or none when the log is missing or a line cannot be read."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        events = [json.loads(line) for line in lines if line.strip()]
    except (OSError, UnicodeDecodeError, ValueError):
        return []
    if not all(isinstance(e, dict) and isinstance(e.get("type"), str) for e in events):
        return []
    return events


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _unlogged(record: str, logged_runs: int) -> str:
    """conversation.md up to the runs the log has: the last `logged_runs` runs are left out."""
    starts = [match.start() for match in RUN_HEADING.finditer(record)]
    if not starts:  # not written run by run: all of it, unless the log has the runs
        return "" if logged_runs else record
    unlogged = len(starts) - logged_runs
    if unlogged <= 0:
        return ""
    return record[: starts[unlogged]] if unlogged < len(starts) else record


def _message(event: dict) -> dict | None:
    """An event as the model saw it in its own run, or None for what it did not see."""
    if event["type"] == "user":
        said = str(event.get("text", ""))
        if said.strip() in COMMANDS:
            return None
        content = RELAYED.format(words=said) if event.get("relayed") else said
        return {"role": "user", "content": content}
    if event["type"] in ("copilot", "choices"):  # choices: the options as text (D-81)
        return {"role": "assistant", "content": str(event.get("text", ""))}
    if event["type"] == "answer" and not event.get("confirmed"):
        reason = str(event.get("reason") or "")
        return {"role": "user", "content": REJECTED.format(reason=reason).strip()}
    if event["type"] == "follows":  # a follow-up's earlier experiment, as first sent (D-77)
        return {"role": "system", "content": str(event.get("content", ""))}
    return None
