"""The demo screen (demo/build.py, docs/IMPLEMENTATION_PLAN.md §4.5, D-78).

The demo is built once into a temporary folder. Its experiment views and dashboards must be
what the local screen's server answers for the same example folders; demo.js itself is
checked by hand in a browser.
"""

import contextlib
import importlib.util
import json
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from experiment_copilot import cli_ui
from experiment_copilot.cli_ui import LocalServer
from experiment_copilot.cli_ui_strings import (
    DEMO_BANNER,
    DEMO_FOOT,
    DEMO_RECOMPUTE,
    DEMO_REFUSAL,
    DEMO_TITLE,
    STRINGS,
)
from experiment_copilot.text_ko import KO

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def load_builder():
    spec = importlib.util.spec_from_file_location("demo_build", ROOT / "demo" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


demo = load_builder()


def tree(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def read(site: Path, name: str):
    return json.loads((site / name).read_text(encoding="utf-8"))


def expected_experiments() -> dict[str, str]:
    """Experiment id -> example folder name, worked out from the examples themselves."""
    found = {}
    for example in sorted(p for p in EXAMPLES.iterdir() if (p / "spec.json").is_file()):
        spec_id = json.loads((example / "spec.json").read_text(encoding="utf-8"))["id"]
        outputs = sorted(p.parent.name for p in example.glob("output/*/analysis.json"))
        if len(outputs) > 1:
            found |= {f"{spec_id}-{name.replace('_', '-')}": example.name for name in outputs}
        else:
            found[spec_id] = example.name
    return found


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """(the built demo, the examples' files before it was built)."""
    before = tree(EXAMPLES)
    site = tmp_path_factory.mktemp("demo")
    demo.build(site, "ko")
    return site, before


def test_every_example_and_scenario_is_listed_and_the_korean_one_opens_first(built):
    site, _ = built
    expected = expected_experiments()
    listed = read(site, "data/experiments.json")

    assert {item["id"] for item in listed} == set(expected)
    assert len(expected) == 12
    opened = read(site, "data/strings.json")["demo"]["open"]
    assert expected[opened] == "trial_ko"
    srm = next(item for item in listed if item["id"].endswith("-srm"))
    assert srm["title"] == "srm · Signup button redesign"  # the scenario first: lists cut
    trial = next(item for item in listed if item["id"] == opened)
    assert trial["title"] == "무료 체험 기간 14일 연장"


def test_each_experiment_has_its_view_and_each_analysis_its_dashboard(built):
    site, _ = built
    for spec_id, example in expected_experiments().items():
        shown = read(site, f"data/experiments/{spec_id}.json")
        analyzed = example != "studio_call"
        assert shown["id"] == spec_id
        assert shown["dashboard"] == (1 if analyzed else None)
        assert (site / f"data/dashboards/{spec_id}.json").is_file() == analyzed
        assert bool(shown["report_html"]) == analyzed


def get(url: str):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read())


def test_the_views_are_what_the_local_screen_answers(tmp_path):
    work = tmp_path / "work"
    first = demo.collect(EXAMPLES, work)
    files = demo.answers(work, "ko", first)
    with contextlib.chdir(work):
        server = LocalServer(0, demo.EXPERIMENTS, None, "ko")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}/api"
        try:
            strings = get(f"{base}/strings")
            listed = get(f"{base}/experiments")
            views = {i["id"]: get(f"{base}/experiments/{i['id']}") for i in listed}
            boards = {
                i: get(f"{base}/experiments/{i}/dashboard")
                for i, v in views.items()
                if v["dashboard"]
            }
        finally:
            server.shutdown()
            server.server_close()

    assert files["strings.json"] == strings | {"demo": {"open": first}}
    assert files["experiments.json"] == listed
    for spec_id, view in views.items():
        shown = files[f"experiments/{spec_id}.json"]
        assert shown == view | {"dashboard": 1 if view["dashboard"] else None}
    assert set(boards) == {name.split("/")[1][:-5] for name in files if name.startswith("dash")}
    for spec_id, board in boards.items():
        shown = files[f"dashboards/{spec_id}.json"]
        reason = board["unavailable"] or KO[DEMO_RECOMPUTE]
        assert shown == board | {"unavailable": reason}


def test_the_dashboard_keeps_its_own_reason_or_says_the_demo_cannot(built):
    site, _ = built

    def reason(suffix):
        name = next(n for n in expected_experiments() if n.endswith(suffix))
        return read(site, f"data/dashboards/{name}.json")["unavailable"]

    assert reason("free-trial-14d") == KO[DEMO_RECOMPUTE]  # dates and segments: could
    assert reason("-improvement") == KO[DEMO_RECOMPUTE]
    assert reason("-improvement-totals") == "A CSV of totals has no units to pick from."
    assert reason("-cross-assigned") == "The analysis stopped at a data quality check."
    assert reason("-srm") == (
        "This analysis has no assignment dates or segment columns to pick from."
    )


def test_the_page_uses_relative_paths_and_stands_in_for_the_server_first(built):
    site, _ = built
    page = (site / "index.html").read_text(encoding="utf-8")

    assert '"/static/' not in page and "127.0.0.1" not in page
    order = [page.index(f'src="static/{name}"') for name in ("demo.js", "report.js", "app.js")]
    assert order == sorted(order)
    assert '<link rel="stylesheet" href="static/demo.css">' in page
    assert '<html lang="ko">' in page
    assert f"<title>{KO[DEMO_TITLE]}</title>" in page
    assert f">{KO[DEMO_BANNER]}</p>" in page
    assert f">{KO[DEMO_FOOT]}</p>" in page


def test_the_screen_scripts_are_the_local_screens_own(built):
    site, _ = built
    for name in cli_ui.STATIC:
        if name != "index.html":
            assert (site / "static" / name).read_bytes() == (cli_ui.WEB / name).read_bytes()
    script = (site / "static" / "demo.js").read_text(encoding="utf-8")
    assert f'"{DEMO_REFUSAL}"' in script  # translated through the screen's strings
    strings = read(site, "data/strings.json")
    assert strings["lang"] == "ko"
    assert strings["strings"] == {s: KO[s] for s in STRINGS}


def test_no_file_names_a_folder_of_this_computer(built):
    site, _ = built
    for content in tree(site).values():
        text = content.decode("utf-8").lower()
        for folder in (ROOT, Path.home(), site):
            for form in (str(folder), folder.as_posix(), json.dumps(str(folder))[1:-1]):
                assert form.lower() not in text


def test_a_file_that_names_a_folder_is_not_written(tmp_path):
    written = {"data/x.json": json.dumps({"path": str(tmp_path / "experiments" / "a")})}
    with pytest.raises(demo.BuildError):
        demo.check_paths(written, tmp_path)
    demo.check_paths({"data/x.json": '{"path": "experiments/a"}'}, tmp_path)


def test_the_examples_are_left_as_they_were(built):
    _, before = built
    assert tree(EXAMPLES) == before


def test_building_again_gives_the_same_files_and_replaces_the_earlier_demo(built):
    site, _ = built
    first = tree(site)
    (site / "data" / "stale.json").write_text("{}", encoding="utf-8")

    demo.build(site, "ko")

    assert tree(site) == first


def test_the_script_starts_on_its_own():
    # In a new Python: in this one the modules are loaded, which hides a circular import.
    script = [sys.executable, str(ROOT / "demo" / "build.py"), "--help"]
    ran = subprocess.run(script, capture_output=True, timeout=60)
    assert ran.returncode == 0, ran.stderr.decode(errors="replace")


def test_a_folder_that_holds_something_else_is_refused_before_building(tmp_path, capsys):
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")

    assert demo.main(["--out", str(tmp_path)]) == 1

    assert "not empty" in capsys.readouterr().err
    assert tree(tmp_path) == {"notes.txt": b"mine"}
