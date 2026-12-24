"""Build the demo screen (docs/IMPLEMENTATION_PLAN.md §4.5, D-78): the local screen over the
examples as static files, for people who have not installed the tool.

    uv run python demo/build.py [--out dist/demo] [--lang ko]

The examples are put together as the local screen's experiment folders, and every answer
the screen asks its server for (GET) is written ahead of time by the server's own
functions. The screen's scripts are used as they are; demo.js answers from those files in
place of a server and refuses everything else. Nothing here computes or judges: the numbers
and decisions are those of the examples' analyses.
"""

import argparse
import contextlib
import json
import shutil
import sys
import tempfile
from html import escape
from pathlib import Path

from experiment_copilot import cli_ui, cli_ui_dashboard, cli_ui_experiments, text
from experiment_copilot.cli_ui_strings import (
    DEMO_BANNER,
    DEMO_FOOT,
    DEMO_RECOMPUTE,
    DEMO_TITLE,
    STRINGS,
)
from experiment_copilot.models import ExperimentSpec

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EXAMPLES = ROOT / "examples"
OPEN_FIRST = "trial_ko"  # the Korean example, from its design to its report
EXPERIMENTS = Path("experiments")  # in the work folder, as the local screen's --out
OWN_FILES = ("demo.js", "demo.css")


class BuildError(Exception):
    """The demo cannot be built as it should be; nothing is written."""


def collect(examples: Path, work: Path) -> str:
    """Put the examples together in `work` as the local screen's experiment folders: one for
    each example, or for each scenario when its output has several (the scenario after the
    id and before the title, so a narrow list still tells them apart). Each analyzed file
    goes to the path its analysis names, from the repository root, so the dashboard gives
    the local screen's reasons. Returns the folder to open first."""
    first = None
    for example in sorted(p for p in examples.iterdir() if (p / "spec.json").is_file()):
        spec = json.loads((example / "spec.json").read_text(encoding="utf-8"))
        outputs = example / "output"
        scenarios = sorted(p for p in outputs.glob("*") if (p / "analysis.json").is_file())
        several = len(scenarios) > 1
        for scenario in scenarios or [None]:
            name, shown = spec["id"], spec
            if several:
                name = f"{spec['id']}-{scenario.name.replace('_', '-')}"
                shown = spec | {"title": f"{scenario.name.replace('_', ' ')} · {spec['title']}"}
            folder = work / EXPERIMENTS / name
            folder.mkdir(parents=True)  # two examples with one id would stop here
            body = json.dumps(shown, ensure_ascii=False, indent=2) + "\n"
            (folder / "spec.json").write_text(body, encoding="utf-8")
            for document in ("design.md", "conversation.md"):
                if (example / document).is_file():
                    shutil.copyfile(example / document, folder / document)
            if scenario is not None:
                for document in ("analysis.json", "report.md"):
                    shutil.copyfile(scenario / document, folder / document)
                _place_analyzed(scenario / "analysis.json", examples.parent, work)
            if example.name == OPEN_FIRST:
                first = name
    if first is None:
        raise BuildError(f"No example {OPEN_FIRST} in {examples}.")
    return first


def _place_analyzed(analysis: Path, root: Path, work: Path) -> None:
    analyzed = Path(json.loads(analysis.read_text(encoding="utf-8"))["input"]["path"])
    if analyzed.is_absolute() or ".." in analyzed.parts or not (root / analyzed).is_file():
        return  # the dashboard then says the file is not there, as the local screen would
    (work / analyzed).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / analyzed, work / analyzed)


def answers(work: Path, lang: str, first: str) -> dict[str, object]:
    """What the local screen's server answers each GET with, by the file it is written to.
    Three differences: the strings name the experiment to open first, an analysis's time is
    1 (the screen only compares it), and a dashboard that could compute again says why it
    cannot here."""
    t = text.translator(lang)
    strings = {"lang": lang, "strings": {s: t(s) for s in STRINGS}, "demo": {"open": first}}
    with contextlib.chdir(work):
        listed = cli_ui_experiments.listed(EXPERIMENTS, lang)
        files: dict[str, object] = {"strings.json": strings, "experiments.json": listed}
        for item in listed:
            path = EXPERIMENTS / item["id"] / "spec.json"
            spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
            shown = cli_ui_experiments.detail(path, spec, lang)
            if shown["dashboard"] is not None:
                shown["dashboard"] = 1
                board = cli_ui_dashboard.view(path, spec)
                if board["unavailable"] is None:
                    board["unavailable"] = t(DEMO_RECOMPUTE)
                files[f"dashboards/{item['id']}.json"] = board
            files[f"experiments/{item['id']}.json"] = shown
    return files


def page(lang: str) -> str:
    """The local screen's index.html with relative paths, the demo's script before the
    others (it stands in for the server), and the demo's notice."""
    t = text.translator(lang)
    html = (cli_ui.WEB / "index.html").read_text(encoding="utf-8").replace('"/static/', '"static/')
    changes = (
        ('<html lang="en">', f'<html lang="{lang}">'),
        ("<title>Experiment Copilot</title>", f"<title>{escape(t(DEMO_TITLE))}</title>"),
        (
            '<link rel="stylesheet" href="static/style.css">',
            '<link rel="stylesheet" href="static/style.css">\n'
            '  <link rel="stylesheet" href="static/demo.css">',
        ),
        (
            'data-t="Open on 127.0.0.1 only">Open on 127.0.0.1 only<',
            f'data-t="{escape(DEMO_FOOT)}">{escape(t(DEMO_FOOT))}<',
        ),
        (
            '<main class="main">',
            '<main class="main">\n'
            f'      <p class="demo-banner" data-t="{escape(DEMO_BANNER)}">'
            f"{escape(t(DEMO_BANNER))}</p>",
        ),
        (
            '<script src="static/report.js"></script>',
            '<script src="static/demo.js"></script>\n  <script src="static/report.js"></script>',
        ),
    )
    for old, new in changes:
        if html.count(old) != 1:
            raise BuildError(f"index.html does not have {old!r} once.")
        html = html.replace(old, new)
    if "/static/" in html:
        raise BuildError("index.html still has an absolute /static/ path.")
    return html


def check_paths(written: dict[str, str], *folders: Path) -> None:
    """No file may name a folder of this computer (the work folder, the repository, home)."""
    for folder in folders:
        forms = {str(folder), folder.as_posix(), json.dumps(str(folder))[1:-1]}
        for name, content in written.items():
            lowered = content.lower()
            if any(form.lower() in lowered for form in forms):
                raise BuildError(f"{name} names a folder of this computer.")


def build(out: Path, lang: str, examples: Path = EXAMPLES) -> list[Path]:
    """Write the demo into `out`: index.html, static/ and data/. Returns the files written."""
    earlier = _earlier_demo(out)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        first = collect(examples, work)
        written = {
            f"data/{name}": json.dumps(payload, ensure_ascii=False)
            for name, payload in answers(work, lang, first).items()
        }
        written["index.html"] = page(lang)
        check_paths(written, work, work.resolve(), examples.parent, Path.home())
    if earlier:
        (out / "index.html").unlink()
        for folder in ("data", "static"):
            shutil.rmtree(out / folder, ignore_errors=True)
    paths = []
    for name, content in written.items():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        paths.append(target)
    static = out / "static"
    static.mkdir(parents=True, exist_ok=True)
    sources = [cli_ui.WEB / n for n in cli_ui.STATIC if n != "index.html"]
    for source in sources + [HERE / n for n in OWN_FILES]:
        shutil.copyfile(source, static / source.name)
        paths.append(static / source.name)
    return paths


def _earlier_demo(out: Path) -> bool:
    """Whether `out` holds an earlier demo, to be replaced. Any other folder that is not
    empty is refused before anything is built."""
    if not out.exists() or not any(out.iterdir()):
        return False
    index = out / "index.html"
    if index.is_file() and "static/demo.js" in index.read_text(encoding="utf-8"):
        return True
    raise BuildError(f"{out} is not empty and does not hold an earlier demo.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the demo screen from the examples.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "demo")
    parser.add_argument("--lang", choices=("ko", "en"), default="ko", help="screen language")
    args = parser.parse_args(argv)
    try:
        written = build(args.out, args.lang)
    except BuildError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Wrote {len(written)} files to {args.out}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
