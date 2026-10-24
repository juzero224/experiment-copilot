import re
from pathlib import Path

from experiment_copilot import config

PLAN = Path(__file__).resolve().parents[1] / "docs" / "IMPLEMENTATION_PLAN.md"
TABLE_ROW = re.compile(r"^\| `([A-Z][A-Z0-9_]+)` \| ([^|]+) \|", re.MULTILINE)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def plan_constants() -> dict[str, list[float]]:
    """Constant names and the numbers in their value cells, from §6.8 of the plan."""
    text = PLAN.read_text(encoding="utf-8")
    section = text.split("### 6.8 ")[1].split("\n## ")[0]
    return {
        name: [float(n) for n in NUMBER.findall(cell)] for name, cell in TABLE_ROW.findall(section)
    }


def as_numbers(value) -> list[float]:
    return [float(v) for v in value] if isinstance(value, tuple) else [float(value)]


def test_config_matches_plan_constants_table():
    in_plan = plan_constants()
    in_code = {name: getattr(config, name) for name in dir(config) if name.isupper()}

    assert in_plan.keys() == in_code.keys()
    for name, numbers in in_plan.items():
        assert as_numbers(in_code[name]) == numbers, name
