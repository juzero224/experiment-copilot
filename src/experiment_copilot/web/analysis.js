// The analysis view (docs/IMPLEMENTATION_PLAN.md §4.5, D-52), loaded after app.js and
// using its helpers. Same order as `expcopilot analyze`: the server checks the data first,
// the fixed questions appear only when the checks pass, then the server analyzes and saves.
// Every check, number and judgment comes from the server; this file only shows and collects.
"use strict";

const ANSWER_CHOICES = [
  ["yes", "yes"],
  ["no", "no"],
  ["unknown", "don't know"],
];

let analysis = freshAnalysis(null);

function freshAnalysis(id) {
  return {
    id, // the experiment this view belongs to
    file: null, // the chosen File
    columns: { user_col: "", variant_col: "", encoding: "" },
    checked: null, // the server's answer to the data check
    answers: {},
    interpret: true,
    busy: "", // what is running, shown instead of the buttons
    error: "",
    result: null, // summary, notes and report_html after saving
  };
}

function showAnalysis() {
  if (analysis.id !== state.experimentId) analysis = freshAnalysis(state.experimentId);
  const body = $("analysis-body");
  body.replaceChildren(dataCard(), dbCard(analysis.busy, fetchResults));
  if (analysis.checked && !analysis.result) body.append(checkedCard());
  if (analysis.busy) body.append(element("p", "thinking", analysis.busy));
  if (analysis.error) body.append(element("p", "error", analysis.error));
  if (analysis.result) body.append(...resultParts());
}

function dataCard() {
  const card = element("section", "card");
  card.append(element("p", "card-title", t("Results data")));
  card.append(element("p", "hint", t("Choose the results CSV: one row per randomized unit, or one row per group with totals. The design document lists the columns under Results data to collect.")));

  const row = element("div", "file-row");
  const input = element("input");
  input.type = "file";
  input.accept = ".csv,text/csv";
  input.id = "csv-file";
  input.className = "sr";
  const choose = element("label", "pill", t("Choose file"));
  choose.htmlFor = "csv-file";
  const name = element("span", "file-name", analysis.file ? analysis.file.name : "");
  input.addEventListener("change", () => {
    analysis = { ...freshAnalysis(state.experimentId), file: input.files[0] || null, columns: analysis.columns };
    showAnalysis();
  });
  row.append(input, choose, name);
  card.append(row);

  const details = element("details", "columns");
  details.append(element("summary", "", t("Column names and encoding")));
  for (const [key, label, placeholder] of [
    ["user_col", t("Id column"), "user_id"],
    ["variant_col", t("Variant column"), "variant"],
    ["encoding", t("Encoding (blank: UTF-8, then CP949)"), ""],
  ]) {
    const field = element("label", "field");
    const box = element("input");
    box.value = analysis.columns[key];
    box.placeholder = placeholder;
    box.addEventListener("input", () => {
      analysis.columns[key] = box.value;
    });
    field.append(element("span", "", label), box);
    details.append(field);
  }
  details.open = Object.values(analysis.columns).some(Boolean);
  card.append(details);
  card.append(element("p", "note", t("A copy is saved in this experiment's data folder and stays on this computer. Only aggregates go to OpenAI, for the AI interpretation.")));

  const check = element("button", "pill dark", t("Check the data"));
  check.type = "button";
  check.disabled = !analysis.file || Boolean(analysis.busy);
  check.addEventListener("click", checkData);
  const actions = element("div", "actions");
  actions.append(check);
  card.append(actions);
  return card;
}

function checkedCard() {
  const checked = analysis.checked;
  const card = element("section", checked.passed ? "card" : "card confirm");
  if (checked.fetched) card.append(element("p", "summary-line", checked.fetched)); // D-61
  for (const warning of checked.warnings) card.append(element("p", "warn-line", warning));
  if (checked.passed) {
    card.append(element("p", "passed", t("Data checks passed.")));
    card.append(element("p", "card-title", t("How the experiment ran")));
    card.append(element("p", "hint", t("Your answers are recorded as your statements; the data cannot check them.")));
    for (const question of checked.questions) card.append(questionField(question));
  } else {
    const problems = element("div", "problems");
    for (const line of checked.problems) problems.append(element("p", "", line));
    card.append(problems);
  }
  const interpret = element("label", "check");
  const box = element("input");
  box.type = "checkbox";
  box.checked = analysis.interpret;
  box.addEventListener("change", () => {
    analysis.interpret = box.checked;
  });
  interpret.append(box, element("span", "", t("Add the AI interpretation (it cannot change the decision)")));
  card.append(interpret);

  const answered = checked.questions.every((q) => analysis.answers[q.code]);
  const go = element("button", "pill dark", checked.passed ? t("Analyze") : t("Make the report"));
  go.type = "button";
  go.disabled = !answered || Boolean(analysis.busy);
  go.addEventListener("click", runAnalysis);
  const actions = element("div", "actions");
  actions.append(go);
  if (!answered) actions.append(element("span", "hint", t("Answer every question to analyze.")));
  card.append(actions);
  return card;
}

function questionField(question) {
  const field = element("div", "question");
  const label = element("p", "", `${question.code} ${question.text}`);
  label.id = `question-${question.code}`;
  field.setAttribute("role", "radiogroup");
  field.setAttribute("aria-labelledby", label.id);
  field.append(label);
  const choices = element("div", "choices");
  for (const [value, label] of ANSWER_CHOICES) {
    const option = element("label", "choice");
    const radio = element("input");
    radio.type = "radio";
    radio.name = question.code;
    radio.value = value;
    radio.checked = analysis.answers[question.code] === value;
    radio.addEventListener("change", () => {
      analysis.answers[question.code] = value;
      showAnalysis();
    });
    option.append(radio, element("span", "", t(label)));
    choices.append(option);
  }
  field.append(choices);
  return field;
}

function resultParts() {
  const result = analysis.result;
  const card = element("section", "card result");
  card.append(element("p", "card-title", t("Analysis saved")));
  let reasons = null; // the summary's "  - " lines become a list
  for (const [index, line] of result.summary.entries()) {
    if (line.startsWith("  - ")) {
      if (!reasons) card.append((reasons = element("ul", "facts")));
      reasons.append(element("li", "", line.slice(4)));
    } else {
      reasons = null;
      card.append(element("p", index === 0 ? "summary-line lead" : "summary-line", line));
    }
  }
  for (const note of result.notes) card.append(element("p", "warn-line", note));
  const again = element("button", "pill", t("Analyze other data"));
  again.type = "button";
  again.addEventListener("click", () => {
    analysis = freshAnalysis(state.experimentId);
    showAnalysis();
  });
  const actions = element("div", "actions");
  actions.append(again);
  card.append(actions);

  const report = element("article", "doc");
  report.innerHTML = result.report_html; // built and escaped by markdown_html on the server
  window.expcopilotReport?.(report); // report.js: tooltips, sorting, metric buttons (D-66)
  return [card, report];
}

// The file goes as it is (D-54): the browser streams it from disk and the server writes it
// as it arrives, so a large CSV is never held whole in memory on either side.
async function sendFile(path, file) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

async function during(label, work) {
  analysis.busy = label;
  analysis.error = "";
  showAnalysis();
  try {
    await work();
  } catch (error) {
    analysis.error = error.message;
  } finally {
    analysis.busy = "";
    showAnalysis();
  }
}

function checkData() {
  return during(t("Checking the data..."), async () => {
    const id = encodeURIComponent(state.experimentId);
    const query = new URLSearchParams({ name: analysis.file.name, ...analysis.columns });
    analysis.checked = await sendFile(`/api/experiments/${id}/data?${query}`, analysis.file);
    analysis.answers = {};
  });
}

// --- from the user's database (D-61) -------------------------------------------------
// The server runs the SQL file in the experiment's folder; the screen only shows it and
// asks for the run. No SQL goes from the browser to the server.

function dbCard(busy, fetchData) {
  const query = state.experiment.query;
  const card = element("section", "card");
  card.append(element("p", "card-title", t("From the database")));
  if (query.sql) {
    const details = element("details", "columns");
    details.append(element("summary", "", `${t("Query")}: ${query.path}`));
    details.append(element("pre", "screen", query.sql));
    card.append(details);
  } else {
    card.append(element("p", "hint", t("Write the query in this file in the experiment's folder. It runs as written, so use a read-only account, and name the columns as the design document lists them.")));
    card.append(element("p", "file-name", query.path));
  }
  if (query.database) card.append(element("p", "note", `${t("Database")}: ${query.database}`));
  else card.append(element("p", "hint", t("Set EXPCOPILOT_DB_URL to your database's SQLAlchemy URL before starting the screen.")));

  const go = element("button", "pill", t("Fetch from the database"));
  go.type = "button";
  go.disabled = !query.sql || !query.database || Boolean(busy);
  go.addEventListener("click", fetchData);
  const actions = element("div", "actions");
  actions.append(go);
  card.append(actions);
  return card;
}

function fetchResults() {
  return during(t("Fetching from the database..."), async () => {
    const id = encodeURIComponent(state.experimentId);
    const checked = await api(`/api/experiments/${id}/fetch`, {});
    analysis = { ...freshAnalysis(state.experimentId), checked }; // default column names
  });
}

function runAnalysis() {
  return during(t("Analyzing... The AI interpretation can take a little while."), async () => {
    const id = encodeURIComponent(state.experimentId);
    analysis.result = await api(`/api/experiments/${id}/analyze`, {
      file: analysis.checked.file,
      ...analysis.columns,
      answers: analysis.checked.passed ? analysis.answers : {},
      interpret: analysis.interpret,
    });
    await refreshExperiment(); // the report button appears
  });
}

// --- baseline from past data, for a draft (D-57) -----------------------------------
// The server computes the rate, or the mean and standard deviation, and records them in
// the design; this view only sends the file and shows what was recorded.

let baseline = freshBaseline(null);

function freshBaseline(id) {
  return { id, file: null, columns: { user_col: "", encoding: "" }, busy: "", error: "", result: null };
}

function showBaseline() {
  if (baseline.id !== state.experimentId) baseline = freshBaseline(state.experimentId);
  const body = $("analysis-body");
  body.replaceChildren(baselineCard(), dbCard(baseline.busy, fetchPastData));
  if (baseline.busy) body.append(element("p", "thinking", baseline.busy));
  if (baseline.error) body.append(element("p", "error", baseline.error));
  if (baseline.result) body.append(baselineResult());
}

function baselineCard() {
  const card = element("section", "card");
  card.append(element("p", "card-title", t("Past data")));
  card.append(element("p", "hint", t("Choose a CSV from before the experiment: one row per randomized unit with its id and the primary metric's columns. The code computes the baseline and its standard deviation; the file stays on this computer and the AI never sees it.")));

  const row = element("div", "file-row");
  const input = element("input");
  input.type = "file";
  input.accept = ".csv,text/csv";
  input.id = "past-file";
  input.className = "sr";
  const choose = element("label", "pill", t("Choose file"));
  choose.htmlFor = "past-file";
  const name = element("span", "file-name", baseline.file ? baseline.file.name : "");
  input.addEventListener("change", () => {
    baseline = { ...freshBaseline(state.experimentId), file: input.files[0] || null, columns: baseline.columns };
    showBaseline();
  });
  row.append(input, choose, name);
  card.append(row);

  const details = element("details", "columns");
  details.append(element("summary", "", t("Column names and encoding")));
  for (const [key, label, placeholder] of [
    ["user_col", t("Id column"), "user_id"],
    ["encoding", t("Encoding (blank: UTF-8, then CP949)"), ""],
  ]) {
    const field = element("label", "field");
    const box = element("input");
    box.value = baseline.columns[key];
    box.placeholder = placeholder;
    box.addEventListener("input", () => {
      baseline.columns[key] = box.value;
    });
    field.append(element("span", "", label), box);
    details.append(field);
  }
  details.open = Object.values(baseline.columns).some(Boolean);
  card.append(details);

  const compute = element("button", "pill dark", t("Compute the baseline"));
  compute.type = "button";
  compute.disabled = !baseline.file || Boolean(baseline.busy);
  compute.addEventListener("click", computeBaseline);
  const actions = element("div", "actions");
  actions.append(compute);
  card.append(actions);
  return card;
}

async function recordBaseline(label, request) {
  baseline.busy = label;
  baseline.error = "";
  showBaseline();
  try {
    baseline.result = await request(encodeURIComponent(state.experimentId));
    await refreshExperiment(); // the design document now shows the recorded inputs
  } catch (error) {
    baseline.error = error.message;
  } finally {
    baseline.busy = "";
    showBaseline();
  }
}

function computeBaseline() {
  return recordBaseline(t("Computing the baseline..."), (id) => {
    const query = new URLSearchParams({ name: baseline.file.name, ...baseline.columns });
    return sendFile(`/api/experiments/${id}/baseline?${query}`, baseline.file);
  });
}

function fetchPastData() {
  return recordBaseline(t("Fetching from the database..."), async (id) => {
    const result = await api(`/api/experiments/${id}/fetch`, {});
    return { ...result, lines: [result.fetched, ...result.lines] };
  });
}

function baselineResult() {
  const card = element("section", "card result");
  card.append(element("p", "card-title", t("Recorded in the design")));
  const values = element("ul", "facts");
  for (const item of baseline.result.values) values.append(element("li", "", `${item.label}: ${item.value}`));
  card.append(values);
  for (const line of baseline.result.lines) card.append(element("p", "summary-line", line));
  const open = element("button", "pill", t("Design document"));
  open.type = "button";
  open.addEventListener("click", () => showView("design"));
  const actions = element("div", "actions");
  actions.append(open);
  card.append(actions);
  return card;
}
