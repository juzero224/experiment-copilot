import re
from pathlib import Path

from experiment_copilot import config

PLAN = Path(__file__).resolve().parents[1] / "docs" / "IMPLEMENTATION_PLAN.md"
TABLE_ROW = re.compile(r"^\| `([A-Z][A-Z0-9_]+)` \| ([^|]+) \|", re.MULTILINE)
NUMBER = re.compile(r"\d+(?:\.\d+)?")


def plan_constants() -> dict[str, str]:
    """Constant names and their value cells, from the §6.8 table of the plan."""
    text = PLAN.read_text(encoding="utf-8")
    section = text.split("### 6.8 ")[1].split("\n## ")[0]
    return {name: cell.strip() for name, cell in TABLE_ROW.findall(section)}


def matches(value, cell: str) -> bool:
    """A string constant must equal the cell (without backticks); numbers must match."""
    if isinstance(value, str):
        return cell.strip("`") == value
    numbers = [float(v) for v in value] if isinstance(value, tuple) else [float(value)]
    return numbers == [float(n) for n in NUMBER.findall(cell)]


def test_config_matches_plan_constants_table():
    in_plan = plan_constants()
    in_code = {name: getattr(config, name) for name in dir(config) if name.isupper()}

    assert in_plan.keys() == in_code.keys()
    for name, cell in in_plan.items():
        assert matches(in_code[name], cell), name


def test_model_name_prefers_explicit_choice_then_environment(monkeypatch):
    monkeypatch.delenv("EXPCOPILOT_MODEL", raising=False)
    assert config.model_name() == config.DEFAULT_MODEL

    monkeypatch.setenv("EXPCOPILOT_MODEL", "from-env")
    assert config.model_name() == "from-env"
    assert config.model_name("explicit") == "explicit"
