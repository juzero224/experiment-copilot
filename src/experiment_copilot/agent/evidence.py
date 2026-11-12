"""Evidence checks: a number the agent records must be in the user's own words
(docs/IMPLEMENTATION_PLAN.md §5.3, CLAUDE.md rule 2). Split from tools.py when it
passed 400 lines (§2.3 rule 5)."""

import math
import re
import unicodedata

RATE_FIELDS = {
    "baseline_rate",
    "mde",
    "margin",  # a guardrail's acceptable worsening, read like the MDE (D-63)
    "alpha",
    "power",
    "treatment_share",
    "traffic_fraction",
}

# A number, then an optional unit: Korean multipliers or percent words, or an attached "k".
NUMBER = re.compile(r"(\d+(?:,\d{3})*(?:\.\d+)?)(?:\s*(%p|%|퍼센트|프로|천|만)|(k)(?![a-z]))?")
MULTIPLIERS = {"천": 1_000, "만": 10_000, "k": 1_000}
PERCENT_UNITS = {"%", "%p", "퍼센트", "프로"}


def evidence_problem(
    field: str, value: float | str, evidence: str, user_messages: list[str]
) -> str | None:
    """Why a recorded value is not backed by the user's words (§5.3), or None if it is."""
    quote = _normalize(evidence)
    if not quote:
        return "Evidence is empty. Quote the user's own words."
    found = cut = False
    for message in user_messages:
        text = _normalize(message)
        start = text.find(quote)
        while start != -1:
            if _cuts_number(text, start, start + len(quote)):
                cut = True
            else:
                found = True
            start = text.find(quote, start + 1)
    if not found:
        if cut:
            return "The quote cuts a number in the user's words. Quote the whole number."
        return "The evidence is not a quote of the user's words. Ask the user and quote the reply."
    if field in ("mde_type", "margin_type"):
        return None
    if not _states_number(quote, float(value), field in RATE_FIELDS):
        return "The quote does not state this number. Ask the user to state it in digits."
    return None


def quotes(message: str, quote: str) -> bool:
    """Whether a non-empty quote is in the message, after the evidence normalization."""
    normalized = _normalize(quote)
    return bool(normalized) and normalized in _normalize(message)


def _normalize(text: str) -> str:
    """Full-width to ASCII, case-insensitive, whitespace collapsed."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


# A number in free text; digits inside identifiers such as "error_v2" are not counted.
TEXT_NUMBER = re.compile(r"(?<![A-Za-z_])\d+(?:[.,]\d+)*(?![A-Za-z_])")


def unsaid_numbers(text: str, user_messages: list[str]) -> list[str]:
    """Numbers in a free-text field that no user message states (CLAUDE.md rule 2).

    Catches a window or a count the model chose itself ("7 days" nobody said). Numbers
    written out in words are not caught.
    """
    said = {number for message in user_messages for number in _text_numbers(message)}
    return sorted(_text_numbers(text) - said)


def _text_numbers(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text)
    return {match.replace(",", "") for match in TEXT_NUMBER.findall(normalized)}


def unsaid_reason(texts: list[str], user_messages: list[str]) -> str | None:
    numbers = sorted({n for text in texts for n in unsaid_numbers(text, user_messages)})
    if not numbers:
        return None
    return (
        f"Contains numbers the user did not say: {', '.join(numbers)}. Ask the user, or write "
        "it without those numbers."
    )


def _cuts_number(text: str, start: int, end: int) -> bool:
    before, quote, after = text[:start], text[start:end], text[end:]
    cuts_start = re.search(r"\d[.,]?$", before) and re.match(r"[.,]?\d", quote)
    cuts_end = re.search(r"\d[.,]?$", quote) and re.match(r"[.,]?\d", after)
    return bool(cuts_start or cuts_end)


def _states_number(quote: str, value: float, is_rate: bool) -> bool:
    for match in NUMBER.finditer(quote):
        number = float(match.group(1).replace(",", ""))
        unit = match.group(2) or match.group(3)
        if unit in MULTIPLIERS:
            candidates = [number * MULTIPLIERS[unit]]
        elif unit in PERCENT_UNITS and is_rate:
            candidates = [number, number / 100]
        else:
            candidates = [number]
        if any(math.isclose(value, c, rel_tol=1e-9, abs_tol=1e-12) for c in candidates):
            return True
    return False
