// The flow view (docs/IMPLEMENTATION_PLAN.md §4.5, D-77), loaded after app.js and using its
// helpers. The server sets every stage, sentence and button from the saved files; this file
// only draws them, and each button opens a view the screen already has or asks the server
// for the copy. Nothing is launched or changed outside this tool.
"use strict";

const STAGE_NAMES = {
  design: "Design",
  data: "Data",
  quality: "Data quality checks",
  validity: "Validity",
  decision: "Decision",
};
// The state shows in words (the stage's label); the mark only repeats it.
const STATE_MARKS = { done: "✓", open: "•", blocked: "✕", partial: "!", waiting: "", hold: "‖", neutral: "–" };
const ACTION_LABELS = {
  continue: "Continue the design",
  baseline: "Baseline from past data",
  analyze: "Upload the results or fetch them from the database",
  copy: "New experiment with the same design",
  report: "See the reasons in the report",
  reanalyze: "Analyze again",
  before_launch: "See the check-before-launch list in the report",
  dashboard: "Explore the results in the dashboard",
  follow_up: "Start designing a follow-up experiment",
};
// The view each button opens; a button whose view is hidden right now is left out.
const ACTION_VIEWS = { baseline: "baseline", analyze: "analysis", reanalyze: "analysis", report: "report", before_launch: "report", dashboard: "dashboard" };

function showFlow() {
  const body = $("flow-body");
  body.replaceChildren();
  const flow = state.experiment?.flow;
  if (!flow) return;
  const list = element("ol", "steps");
  flow.stages.forEach((stage, index) => {
    const item = element("li", `step ${stage.state}`);
    if (stage.key === flow.focus) item.setAttribute("aria-current", "step");
    const rail = element("div", "rail");
    const mark = element("span", "mark", STATE_MARKS[stage.state] ?? "");
    mark.setAttribute("aria-hidden", "true");
    rail.append(mark);
    if (index < flow.stages.length - 1) rail.append(element("span", "rail-line"));
    const main = element("div", "step-body");
    const head = element("p", "step-head");
    head.append(element("span", "step-name", t(STAGE_NAMES[stage.key])), element("span", "step-state", stage.label));
    main.append(head);
    for (const line of stage.lines) main.append(withCode("p", "step-line", line));
    if (stage.key === flow.focus) {
      const box = nextBox(flow);
      if (box) main.append(box);
    }
    item.append(rail, main);
    list.append(item);
  });
  body.append(list);
  body.append(element("p", "note", t("The buttons only open views of this tool. Launching, feature flags and traffic changes are up to you and your experiment platform.")));
}

// Text with `code` spans, as the server writes metric and variant names; all of it as text.
function withCode(tag, className, text) {
  const node = element(tag, className);
  text.split("`").forEach((part, index) => {
    if (part) node.append(index % 2 ? element("code", "", part) : document.createTextNode(part));
  });
  return node;
}

function nextBox(flow) {
  const box = element("div", "next-box");
  if (flow.next.length) {
    box.append(element("p", "box-label", t("Next action · a sentence set by code rules")));
    for (const sentence of flow.next) box.append(withCode("p", "next-line", sentence));
  }
  if (flow.before_launch.length) {
    box.append(element("p", "box-label", t("Check before launch · a list made by code")));
    const list = element("ul", "box-list");
    for (const item of flow.before_launch) list.append(withCode("li", "", item));
    box.append(list);
  }
  if (liveFor(state.experimentId)) {
    // Its spec may still change, so nothing starts from it here (§4.5).
    box.append(element("p", "hint", t("A design conversation is running for this experiment.")));
    return box;
  }
  const shown = flow.actions.filter((id) => !ACTION_VIEWS[id] || !$(`show-${ACTION_VIEWS[id]}`).hidden);
  const extra = element("div", "flow-extra");
  if (shown.length) {
    const buttons = element("div", "actions");
    shown.forEach((id, index) => {
      const button = element("button", index === 0 ? "pill dark" : "pill", t(ACTION_LABELS[id]));
      button.type = "button";
      button.addEventListener("click", () => act(id, flow, extra));
      buttons.append(button);
    });
    box.append(buttons, extra);
  }
  return box.childElementCount ? box : null;
}

function act(id, flow, extra) {
  extra.replaceChildren();
  if (id === "continue") continueDesign(); // app.js
  else if (id === "copy") askCopy(extra);
  else if (id === "follow_up") showNew({ id: state.experimentId, title: state.experiment.title }); // app.js
  else if ((id === "analyze" || id === "reanalyze") && flow.early) warnEarly(extra, flow.early);
  else if (id === "before_launch") openReportAt(flow.report_anchor);
  else go(ACTION_VIEWS[id]); // app.js
}

function warnEarly(extra, warning) {
  // Before the recommended duration has passed: the peeking warning comes first (§4.5).
  const card = element("section", "card confirm");
  card.append(element("p", "warn-line", warning));
  const open = element("button", "pill", t("Open anyway"));
  const cancel = element("button", "pill quiet", t("Cancel"));
  for (const button of [open, cancel]) button.type = "button";
  open.addEventListener("click", () => go("analysis"));
  cancel.addEventListener("click", () => extra.replaceChildren());
  const actions = element("div", "actions");
  actions.append(open, cancel);
  card.append(actions);
  extra.append(card);
}

function openReportAt(heading) {
  go("report");
  const found = [...$("doc").querySelectorAll("h2, h3, h4")].find((node) => node.textContent.trim() === heading);
  found?.scrollIntoView({ block: "start" });
}

async function askCopy(extra) {
  // The same confirmation card as the design conversation; the copy is made only on "confirm".
  const id = encodeURIComponent(state.experimentId);
  extra.append(element("p", "thinking", t("Loading...")));
  let card;
  try {
    card = await api(`/api/experiments/${id}/copy`);
  } catch (error) {
    extra.replaceChildren(element("p", "error", error.message));
    return;
  }
  const section = element("section", "card confirm");
  section.append(element("p", "confirm-title", t("Create a new experiment with this design?")));
  section.append(element("p", "copy-title", card.title));
  const facts = element("ul", "facts");
  for (const fact of card.facts) facts.append(element("li", "", fact));
  section.append(facts);
  if (card.warnings.length) {
    const warnings = element("ul", "warnings");
    for (const warning of card.warnings) warnings.append(element("li", "", warning));
    section.append(warnings);
  }
  section.append(element("p", "hint", t("It is saved as confirmed in a new folder. This experiment's data, queries and analyses are not copied.")));
  const create = element("button", "pill dark", t("Confirm and create"));
  const cancel = element("button", "pill quiet", t("Cancel"));
  for (const button of [create, cancel]) button.type = "button";
  cancel.addEventListener("click", () => extra.replaceChildren());
  create.addEventListener("click", async () => {
    create.disabled = true;
    try {
      const made = await api(`/api/experiments/${id}/copy`, {});
      await openExperiment(made.id, "flow"); // app.js
      window.scrollTo(0, 0);
    } catch (error) {
      create.disabled = false;
      section.append(element("p", "error", error.message));
    }
  });
  const actions = element("div", "actions");
  actions.append(create, cancel);
  section.append(actions);
  extra.replaceChildren(section);
}
