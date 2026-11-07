"""Output language and translation (docs/IMPLEMENTATION_PLAN.md D-41).

English text is the key: tr() returns it as written for English, and the matching
sentence from text_ko.KO for Korean. A sentence missing from KO raises KeyError;
tests/test_text.py finds every one before release. Values are filled in with
str.format, so a Korean sentence may use only some of the values given.
"""

import re
from collections.abc import Callable
from functools import partial

from experiment_copilot.text_ko import KO

HANGUL = re.compile("[가-힣]")


def language(request: str) -> str:
    """'ko' when the experiment request contains Hangul, else 'en' (D-41)."""
    return "ko" if HANGUL.search(request) else "en"


def tr(lang: str, english: str, **values: object) -> str:
    """The sentence in lang, with values filled in."""
    template = KO[english] if lang == "ko" else english
    return template.format(**values) if values else template


def translator(lang: str) -> Callable[..., str]:
    """tr with the language fixed: t("Some sentence {x}.", x=1)."""
    return partial(tr, lang)


def unit_name(unit: str, lang: str) -> str:
    """The randomization unit as written in text; the default 'user' is translated."""
    return tr(lang, "user") if unit == "user" else unit
