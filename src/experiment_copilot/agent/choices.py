"""Questions with options to pick from (docs/IMPLEMENTATION_PLAN.md §5.2, D-81, D-82): the
offer_choices tool, the options written out as text, and the number a user types in the
terminal turned into the option it stands for.

What the user picks becomes their own words, which can be quoted as evidence (§5.3). So an
option may hold only numbers the user said or candidates the code sets, and the model may
not recommend one of those candidates: the user picks the value.
"""

import re
import unicodedata

from experiment_copilot import config, text
from experiment_copilot.agent.evidence import TEXT_NUMBER, unsaid_numbers
from experiment_copilot.agent.tool_types import (
    ChoiceQuestion,
    OfferChoicesArgs,
    ToolOutcome,
    error_result,
)
from experiment_copilot.models import ExperimentSpec

NAME = "offer_choices"
# What follows a candidate: a percentage, but not percentage points; or days, which may also
# be written as the same number of weeks or 30-day months.
PERCENT = re.compile(r"\s*(?:%|퍼센트|프로|percent)(?!\s*(?:p|포인트|point))")
DAYS = re.compile(r"\s*(?:일|-?days?\b)")
WEEKS = re.compile(r"\s*(?:주(?![문식년차])|-?weeks?\b)")  # not 1주문 (one order)
MONTHS = re.compile(r"\s*(?:개월|달(?!러)|-?months?\b)")
ALLOWED = (
    "Without the user's numbers you may offer only relative MDEs or baselines from the first "
    "column of the table, and windows of "
    f"{', '.join(map(str, config.WINDOW_GRID_DAYS))} days."
)
REFUSED = (
    "The user has seen nothing of this message. Correct it and call offer_choices again with "
    "the whole of it; if it was refused before, ask in a plain message instead."
)
PICKS = re.compile(r"\d+(?:[\s,]+\d+)*")


def offer_choices(spec: ExperimentSpec, args: OfferChoicesArgs, messages) -> ToolOutcome:
    labels = [option.label.strip() for q in args.questions for option in q.options]
    problems = []
    if len(set(labels)) < len(labels) or any(not label or "\n" in label for label in labels):
        problems.append("Give every option its own label, on one line.")
    candidates = _candidates(spec)
    for question in args.questions:
        problems += _problems(question, messages, candidates)
    if problems:
        return ToolOutcome(spec, error_result(" ".join((REFUSED, *problems))))
    result = {"ok": True, "next": "The user sees the options and answers in the next message."}
    return ToolOutcome(spec, result, asked=args)


def _candidates(spec: ExperimentSpec) -> dict[re.Pattern, set[float]]:
    """The values the code lets an option hold, by the unit written after them: the first
    column of the table it can show now (D-44; MDE candidates once the baseline is known,
    plausible baselines until then) and the measurement windows."""
    inputs = spec.inputs
    known = inputs.baseline_rate is not None or inputs.baseline_mean is not None
    grid = config.MDE_GRID_RELATIVE if known else config.BASELINE_GRID
    windows = config.WINDOW_GRID_DAYS
    return {
        PERCENT: {round(value * 100, 6) for value in grid},
        DAYS: set(map(float, windows)),
        WEEKS: {days / 7 for days in windows if days % 7 == 0},
        MONTHS: {days / 30 for days in windows if days % 30 == 0},
    }


def _problems(question: ChoiceQuestion, messages, candidates) -> list[str]:
    name, problems = f"'{question.question}'", []
    unsaid, values = set(), set()  # numbers nobody said; the code's candidates on offer
    texts = [" \n ".join((o.label, o.what, o.measures, o.good, o.catch)) for o in question.options]
    for number, words in enumerate(texts, start=1):
        others = set(unsaid_numbers(words, messages))
        from_code = others & _from_code(words, candidates)
        values |= from_code
        unsaid |= others - from_code
        if others and others == from_code and number == question.recommended:
            label = question.options[number - 1].label
            problems.append(
                f"{name}: do not recommend a value the user has not said ('{label}'). "
                "Set recommended to 0, say what each value would mean and let them choose."
            )
    # The question may name the candidates its options offer, and no other.
    asked = set(unsaid_numbers(question.question, messages))
    unsaid |= asked - (values & _from_code(question.question, candidates))
    if unsaid:
        keep = " Keep the recommendation." if question.recommended else ""
        problems.append(
            f"{name} has numbers the user did not say: {', '.join(sorted(unsaid))}. You wrote "
            f"{', '.join(_places(' '.join([question.question, *texts]), unsaid))}. Write it "
            f"without digits ('one call', 'yes or no') or in the user's own words.{keep} {ALLOWED}"
        )
    methods = [option for option in question.options if option.measures.strip()]
    if methods:
        problems += [
            f"{name}: {problem}" for problem in _method_problems(question, methods, messages)
        ]
    if not 0 <= question.recommended <= len(question.options):
        problems.append(f"{name}: recommended is the number of an option, counted from 1.")
    if question.recommended == 0 and not any(TEXT_NUMBER.search(o.label) for o in question.options):
        problems.append(f"{name}: recommend one option.")
    return problems


def _method_problems(question: ChoiceQuestion, methods, messages) -> list[str]:
    """A comparison of methods (D-82) comes after the user's situation is known, and holds
    only what this version can design."""
    problems = []
    if len(messages) < 2:
        problems.append(
            "you know only the user's first request. Ask first, in a plain message, the one or "
            "two things that decide which method fits; compare methods after the answer."
        )
    if len(methods) < len(question.options):
        problems.append("say for every method what it measures, or for no option.")
    uncontrolled = [f"'{option.label}'" for option in methods if not option.random_control]
    if uncontrolled:
        problems.append(
            f"{', '.join(uncontrolled)} has no randomly assigned group that stays as it is "
            "today, so this version cannot design it. Leave it out and say in message, in one "
            "sentence, why it is weaker."
        )
    return problems


def _places(words: str, numbers: set[str]) -> list[str]:
    """The words that hold these numbers: without them the model repeated its mistake."""
    return [
        f"'{word}'"
        for word in dict.fromkeys(unicodedata.normalize("NFKC", words).split())
        if any(m.group().replace(",", "") in numbers for m in TEXT_NUMBER.finditer(word))
    ]


def _from_code(words: str, candidates) -> set[str]:
    """The numbers that are only ever written as one of the code's own candidates."""
    normalized = unicodedata.normalize("NFKC", words)
    good, bad = set(), set()
    for match in TEXT_NUMBER.finditer(normalized):
        number = match.group().replace(",", "")
        allowed = number.count(".") < 2 and any(
            unit.match(normalized, match.end()) and float(number) in values
            for unit, values in candidates.items()
        )
        (good if allowed else bad).add(number)
    return good - bad


def written(asked: OfferChoicesArgs, lang: str) -> str:
    """The question as text, for the terminal, conversation.md and the model's memory. The
    options are numbered through all questions, so that a number means one option."""
    t = text.translator(lang)
    lines, number = [asked.message.strip()], 0
    for question in asked.questions:
        lines += ["", question.question.strip()]
        for position, option in enumerate(question.options, start=1):
            number += 1
            mark = f" ({t('Recommended')})" if position == question.recommended else ""
            lines += [f"{number}. {option.label.strip()}{mark}", f"   - {option.what.strip()}"]
            details = (
                (t("Measures"), option.measures),
                (t("Good"), option.good),
                (t("Trade-off"), option.catch),
            )
            lines += [f"   - {name}: {words.strip()}" for name, words in details if words.strip()]
    return "\n".join(lines).strip()


def event(asked: OfferChoicesArgs, lang: str) -> dict:
    """The question as the screen draws it and the log keeps it (§4.5, D-70)."""
    return {"type": "choices", "text": written(asked, lang)} | asked.model_dump()


def picked(asked: OfferChoicesArgs, typed: str) -> str | None:
    """The labels that typed numbers such as "1 4" stand for, one line each; None when the
    message is not such a pick: another number, or two options of one question."""
    if not PICKS.fullmatch(typed.strip()):
        return None
    numbers = [int(number) for number in re.findall(r"\d+", typed)]
    numbered = [(i, option) for i, q in enumerate(asked.questions) for option in q.options]
    if not all(1 <= number <= len(numbered) for number in numbers):
        return None
    chosen = [numbered[number - 1] for number in numbers]
    if len({question for question, _ in chosen}) < len(chosen):
        return None
    return "\n".join(option.label.strip() for _, option in chosen)
