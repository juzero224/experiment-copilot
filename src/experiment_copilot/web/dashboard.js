// The results dashboard (docs/IMPLEMENTATION_PLAN.md §4.5, §6.11, D-75), loaded after
// app.js and using its helpers. The server computes and draws everything: this file only
// collects the conditions, puts the server's HTML in place, and lets report.js add the
// tooltips and metric buttons. Explored results never change the saved analysis.
"use strict";

let board = freshBoard(null, null);

function freshBoard(id, stamp) {
  return {
    id, // the experiment this view belongs to
    stamp, // its analysis.json as last seen; another analysis starts the view over
    options: null, // what can be picked
    unavailable: null, // why nothing can be computed again, if so
    html: "", // the server's dashboard
    start: "",
    end: "",
    picked: {}, // segment column -> values kept
    busy: false,
    error: "",
  };
}

async function showDashboard() {
  const id = state.experimentId;
  const stamp = state.experiment?.dashboard ?? null;
  if (board.id === id && board.stamp === stamp) {
    drawDashboard();
    return;
  }
  board = freshBoard(id, stamp);
  await askDashboard(undefined);
}

async function askDashboard(body) {
  const id = board.id;
  board.busy = true;
  board.error = "";
  drawDashboard();
  try {
    const answer = await api(`/api/experiments/${encodeURIComponent(id)}/dashboard`, body);
    if (board.id !== id) return; // another experiment was opened meanwhile
    board.options = answer.options;
    board.unavailable = answer.unavailable;
    board.html = answer.html;
  } catch (error) {
    if (board.id !== id) return;
    board.error = error.message;
  }
  board.busy = false;
  if (state.view === "dashboard" && state.experimentId === id) drawDashboard();
}

function drawDashboard() {
  const body = $("dashboard-body");
  body.replaceChildren(conditionsCard());
  if (board.busy) body.append(element("p", "thinking", t("Computing...")));
  if (board.error) body.append(element("p", "error", board.error));
  if (board.html) {
    const view = element("div", "dash-view");
    view.innerHTML = board.html; // built and escaped by dashboard_html on the server
    window.expcopilotReport?.(view); // report.js: tooltips, sortable tables, metric buttons
    body.append(view);
  }
}

function conditionsCard() {
  const card = element("section", "card");
  card.append(element("p", "card-title", t("Conditions")));
  const options = board.options;
  if (!options) return card;
  if (board.unavailable) {
    card.append(element("p", "hint", board.unavailable));
    return card;
  }
  card.append(
    element(
      "p",
      "hint",
      t(
        "Pick conditions to compute again on those units only. The results are explored and " +
          "never change the analysis.",
      ),
    ),
  );
  if (options.first_day) {
    const row = element("div", "date-row");
    for (const [key, label] of [
      ["start", t("From")],
      ["end", t("To")],
    ]) {
      const field = element("label", "field", label);
      const input = element("input");
      input.type = "date";
      input.min = options.first_day;
      input.max = options.last_day;
      input.value = board[key];
      input.addEventListener("change", () => {
        board[key] = input.value;
      });
      field.append(input);
      row.append(field);
    }
    card.append(row);
  }
  for (const column of options.columns) {
    const group = element("fieldset", "segment-pick");
    const name = column.registered ? column.column : `${column.column} · ${t("after the results")}`;
    group.append(element("legend", "", name));
    const choices = element("div", "choices");
    for (const value of column.values) {
      const choice = element("label", "choice");
      const box = element("input");
      box.type = "checkbox";
      box.checked = (board.picked[column.column] || []).includes(value);
      box.addEventListener("change", () => {
        const kept = new Set(board.picked[column.column] || []);
        if (box.checked) kept.add(value);
        else kept.delete(value);
        if (kept.size) board.picked[column.column] = [...kept];
        else delete board.picked[column.column];
      });
      choice.append(box, document.createTextNode(value));
      choices.append(choice);
    }
    group.append(choices);
    card.append(group);
  }
  const actions = element("div", "actions");
  const again = element("button", "pill dark", t("Compute again"));
  const saved = element("button", "pill", t("Back to the saved analysis"));
  for (const button of [again, saved]) {
    button.type = "button";
    button.disabled = board.busy;
  }
  again.addEventListener("click", () => {
    const body = { segments: board.picked };
    if (board.start) body.start = board.start;
    if (board.end) body.end = board.end;
    askDashboard(body);
  });
  saved.addEventListener("click", () => {
    board.start = "";
    board.end = "";
    board.picked = {};
    askDashboard(undefined);
  });
  actions.append(again, saved);
  card.append(actions);
  return card;
}
