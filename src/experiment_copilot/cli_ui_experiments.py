"""The local screen's experiment list and experiment view (docs/IMPLEMENTATION_PLAN.md §4.5,
D-51). Split from cli_ui.py when the flow view (D-77) took it past 400 lines (§2.3 rule 5).
"""

from pathlib import Path

from experiment_copilot import (
    cli_ui_analysis,
    cli_ui_dashboard,
    cli_ui_flow,
    design,
    design_html,
    design_report,
    markdown_html,
    text,
)
from experiment_copilot.cli_ui_design import history_events
from experiment_copilot.models import ExperimentSpec


def listed(out: Path, lang: str) -> list[dict]:
    """Each folder's spec, newest first; a spec that cannot be read is listed last."""
    t = text.translator(lang)
    found, broken = [], []
    folders = sorted(p for p in out.iterdir() if p.is_dir()) if out.is_dir() else []
    for folder in folders:
        path = folder / "spec.json"
        if not path.is_file():
            continue
        try:
            spec = ExperimentSpec.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            broken.append({"id": folder.name, "error": t("Could not read this spec.")})
            continue
        found.append(
            {
                "id": folder.name,
                "title": spec.title,
                "status": spec.status,
                "status_label": t(spec.status),
                "updated_at": spec.updated_at.isoformat(),
            }
        )
    found.sort(key=lambda item: item["updated_at"], reverse=True)
    return found + broken


def detail(path: Path, spec: ExperimentSpec, lang: str) -> dict:
    """Everything the experiment view shows, from the files in its folder."""
    design_md = path.with_name("design.md")
    conversation_md = path.with_name("conversation.md")
    written = (
        design_md.read_text(encoding="utf-8")
        if design_md.is_file()
        else design_report.render_design(design.recompute(spec))
    )
    record = conversation_md.read_text(encoding="utf-8") if conversation_md.is_file() else ""
    # A draft can take its baseline from past data (D-57).
    baseline = spec.status == "draft" and any(
        m.role == "primary" and m.type != "unsupported" for m in spec.metrics
    )
    return {
        "id": path.parent.name,
        "title": spec.title,
        "status": spec.status,
        "status_label": text.tr(lang, spec.status),
        "analyzable": spec.status == "designed" and spec.plan is not None,
        "baseline": baseline,
        "flow": cli_ui_flow.view(path, spec, baseline),  # D-77
        "query": cli_ui_analysis.query_view(path, spec),  # D-61
        "design_html": markdown_html.render(written),
        "design_md": written,  # both to download (D-84)
        "design_page": design_html.document(written, text.language(spec.request)),
        "conversation_html": markdown_html.render(record) if record else "",
        "report_html": cli_ui_analysis.saved_report(path, spec),  # with charts (D-65)
        "dashboard": cli_ui_dashboard.stamp(path),  # D-75
        "conversation_events": history_events(path.parent, text.language(spec.request)),
    }
