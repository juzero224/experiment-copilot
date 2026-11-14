// The local screen (docs/IMPLEMENTATION_PLAN.md §4.5, D-51). It only shows and collects:
// every number, check and decision comes from the server, which runs the CLI's code.
// Text from the user or the model is set with textContent; only HTML that markdown_html
// built and escaped on the server (design documents, the model's Markdown) uses innerHTML.
"use strict";

const strings = {};
const t = (english) => strings[english] ?? english;
const $ = (id) => document.getElementById(id);
const CALC_ICON =
  '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
  'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" ' +
  'height="18" rx="2"/><path d="M8 7h8M8 11h2M14 11h2M8 15h2M14 15h2"/></svg>';

const state = {
  experimentId: null, // the folder on screen
  experiment: null, // its last loaded data
  conversation: null, // id of the conversation started or picked up here
  after: 0, // events already shown
  waiting: null, // "message", "confirm" or null
  ended: true,
  polling: false,
  view: "start",
};

async function api(path, body) {
  const options =
    body === undefined
      ? {}
      : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}

function element(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = content;
  return node;
}

const running = () => state.conversation !== null && !state.ended;
const DOCUMENTS = ["design", "record", "report"];
const HTML_OF = { design: "design_html", record: "conversation_html", report: "report_html" };

// --- views -----------------------------------------------------------------------

function showView(view) {
  state.view = view;
  $("start").hidden = view !== "start";
  $("chat").hidden = view !== "chat";
  $("document").hidden = !DOCUMENTS.includes(view);
  $("analysis").hidden = view !== "analysis" && view !== "baseline";
  $("topbar").hidden = view === "start";
  $("composer-wrap").hidden = !(view === "chat" && state.waiting === "message");
  $("show-chat").hidden = state.conversation === null;
  $("show-design").hidden = state.experimentId === null;
  $("show-record").hidden = state.experimentId === null;
  $("show-analysis").hidden = !state.experiment?.analyzable || running();
  $("show-baseline").hidden = !state.experiment?.baseline || running();
  $("show-report").hidden = !state.experiment?.report_html;
  $("continue").hidden = state.experimentId === null || running();
  for (const name of ["chat", "design", "record", "analysis", "baseline", "report"]) {
    $(`show-${name}`).classList.toggle("active", view === name);
  }
  if (DOCUMENTS.includes(view)) showDocument(view);
  if (view === "analysis") showAnalysis(); // analysis.js
  if (view === "baseline") showBaseline(); // analysis.js
  if (view === "chat" && state.waiting === "message") $("input").focus();
}

function showDocument(view) {
  const doc = $("doc");
  const data = state.experiment;
  doc.replaceChildren();
  $("toc-list").replaceChildren();
  if (!data) return;
  const html = data[HTML_OF[view]];
  if (html) doc.innerHTML = html; // built and escaped by markdown_html on the server
  if (html && view === "report") window.expcopilotReport?.(doc); // report.js (D-66)
  else doc.append(element("p", "empty", t("Nothing recorded yet.")));
  const headings = view === "record" ? [] : [...doc.querySelectorAll("h2")];
  headings.forEach((heading, index) => {
    heading.id = `section-${index}`;
    const link = element("a", "", heading.textContent);
    link.href = `#${heading.id}`;
    const item = element("li");
    item.append(link);
    $("toc-list").append(item);
  });
  $("toc").hidden = headings.length < 2;
}

function showHeader(title, status, label) {
  $("view-title").textContent = title;
  $("view-status").textContent = label || "";
  $("view-status").className = `chip ${status || ""}`;
  $("view-status").hidden = !label;
}

// --- experiments -------------------------------------------------------------------

function ageGroup(iso) {
  if (!iso) return "Older";
  const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(new Date()) - day(new Date(iso))) / 86400000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days <= 7) return "Previous 7 days";
  return "Older";
}

async function loadExperiments() {
  const list = $("experiments");
  const items = await api("/api/experiments");
  list.replaceChildren();
  if (items.length === 0) list.append(element("p", "side-empty", t("No experiments yet.")));
  let group = null;
  for (const item of items) {
    const name = ageGroup(item.updated_at);
    if (name !== group) {
      list.append(element("p", "side-group", t(name)));
      group = name;
    }
    const button = element("button", item.id === state.experimentId ? "side-item selected" : "side-item");
    button.type = "button";
    button.append(element("span", "side-title", item.title || item.id));
    if (item.error) button.append(element("span", "side-status broken", item.error));
    else if (item.status === "designed") button.append(element("span", "side-status designed", item.status_label));
    button.addEventListener("click", () => openExperiment(item.id));
    list.append(button);
  }
}

async function openExperiment(id, view = "design") {
  if (running() && id !== state.experimentId) return; // finish or stop the running one first
  state.experiment = await api(`/api/experiments/${encodeURIComponent(id)}`);
  state.experimentId = id;
  if (!running()) {
    state.conversation = null;
    $("messages").replaceChildren();
  }
  showHeader(state.experiment.title, state.experiment.status, state.experiment.status_label);
  showView(view);
  loadExperiments();
}

async function refreshExperiment() {
  if (!state.experimentId) return;
  state.experiment = await api(`/api/experiments/${encodeURIComponent(state.experimentId)}`);
  showHeader(state.experiment.title, state.experiment.status, state.experiment.status_label);
  showView(state.view); // the analysis and report buttons depend on the experiment
}

// --- conversation --------------------------------------------------------------------

function showNew() {
  if (running()) return;
  state.experimentId = null;
  state.experiment = null;
  state.conversation = null;
  $("start-error").hidden = true;
  showView("start");
  $("request").focus();
  loadExperiments();
}

async function startConversation(body) {
  const data = await api("/api/conversations", body);
  state.conversation = data.conversation;
  state.after = 0;
  state.waiting = null;
  state.ended = false;
  $("messages").replaceChildren();
  if (!state.experimentId) showHeader(body.request, "", "");
  showView("chat");
  poll();
}

async function poll() {
  if (state.polling) return;
  state.polling = true;
  $("thinking").hidden = false;
  $("composer-wrap").hidden = true;
  try {
    for (;;) {
      const data = await api(`/api/conversations/${state.conversation}/events?after=${state.after}`);
      for (const event of data.events) show(event);
      state.after = data.next;
      if (data.ended || data.waiting) {
        state.waiting = data.waiting;
        $("thinking").hidden = true;
        if (data.ended) finish();
        else showView(state.view);
        break;
      }
    }
  } catch (error) {
    $("thinking").hidden = true;
    $("messages").append(element("p", "error", error.message));
  } finally {
    state.polling = false;
  }
}

function show(event) {
  const messages = $("messages");
  const before = messages.childElementCount;
  if (event.type === "user") {
    messages.append(element("div", "msg user", event.text));
  } else if (event.type === "copilot") {
    const reply = element("div", "msg copilot");
    reply.innerHTML = event.html; // the model's Markdown, escaped by markdown_html
    messages.append(reply);
  } else if (event.type === "table") {
    messages.append(computedTable(event));
  } else if (event.type === "confirm") {
    messages.append(confirmCard(event));
  } else if (event.type === "answer") {
    const answer = `${t("Confirm this design?")} ${event.confirmed ? t("yes") : t("no")}`;
    messages.append(element("p", "system", event.reason ? `${answer}. ${event.reason}` : answer));
    for (const part of document.querySelectorAll(".confirm .actions, .confirm .reason-box")) part.remove();
  } else if (event.type === "saved") {
    const first = state.experimentId !== event.spec_id;
    state.experimentId = event.spec_id;
    refreshExperiment();
    if (first) {
      loadExperiments();
      showView(state.view);
    }
  } else if (event.type === "ended") {
    messages.append(element("p", "system ended", event.message));
    if (event.spec_id) state.experimentId = event.spec_id;
  } else if (event.type === "note") {
    messages.append(element("p", "system", event.text));
  } else if (event.type === "divider") {
    messages.append(element("p", "divider", event.text));
  } else if (event.type === "record") {
    // A continued design's runs before the event log, as conversation.md (D-70).
    const record = element("div", "doc record");
    record.innerHTML = event.html; // built and escaped by markdown_html on the server
    messages.append(record);
  }
  if (event.earlier || event.type === "record") {
    for (const node of [...messages.children].slice(before)) node.classList.add("earlier");
  }
  if (state.view === "chat") messages.lastElementChild?.scrollIntoView({ block: "end" });
}

function computedTable(event) {
  // Computed by code and shown as it is (D-45); the title starts with that label.
  const figure = element("figure", "card computed");
  const caption = element("figcaption");
  const split = event.title.indexOf(": ");
  if (split > 0) {
    const badge = element("span", "badge");
    badge.innerHTML = CALC_ICON; // fixed markup above
    badge.append(document.createTextNode(event.title.slice(0, split)));
    caption.append(badge);
  }
  caption.append(element("span", "card-title", split > 0 ? event.title.slice(split + 2) : event.title));
  figure.append(caption);
  const scroll = element("div", "table-scroll");
  const table = element("table", "num");
  const head = element("tr");
  for (const column of event.columns) head.append(element("th", "", column));
  const thead = element("thead");
  thead.append(head);
  const tbody = element("tbody");
  for (const row of event.rows) {
    const line = element("tr");
    for (const value of row) line.append(element("td", "", value));
    tbody.append(line);
  }
  table.append(thead, tbody);
  scroll.append(table);
  figure.append(scroll);
  for (const note of event.notes) figure.append(element("p", "note", note));
  return figure;
}

function confirmCard(event) {
  const card = element("section", "card confirm");
  card.append(element("p", "confirm-title", t("Confirm this design?")));
  const facts = element("ul", "facts");
  for (const fact of event.facts) facts.append(element("li", "", fact));
  card.append(facts);
  if (event.warnings.length) {
    const warnings = element("ul", "warnings");
    for (const warning of event.warnings) warnings.append(element("li", "", warning));
    card.append(warnings);
  }
  const details = element("details", "screen-details");
  details.append(element("summary", "", t("Show the full confirmation screen")));
  details.append(element("pre", "screen", event.screen));
  card.append(details);
  if (event.earlier) return card; // answered in an earlier run (D-70)

  const actions = element("div", "actions");
  const yes = element("button", "pill dark", t("Confirm"));
  const change = element("button", "pill", t("Suggest changes"));
  const reasonBox = element("div", "reason-box");
  const reason = element("textarea", "reason");
  const send = element("button", "pill dark", t("Send"));
  for (const button of [yes, change, send]) button.type = "button";
  reason.rows = 2;
  reason.placeholder = t("What should change? (optional)");
  reasonBox.hidden = true;
  reasonBox.append(reason, send);
  yes.addEventListener("click", () => answer(true, ""));
  change.addEventListener("click", () => {
    reasonBox.hidden = false;
    reason.focus();
  });
  send.addEventListener("click", () => answer(false, reason.value));
  actions.append(yes, change);
  card.append(actions, reasonBox);
  return card;
}

async function answer(confirmed, reason) {
  await api(`/api/conversations/${state.conversation}/confirm`, { confirmed, reason });
  state.waiting = null;
  poll();
}

async function send(event) {
  event.preventDefault();
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  state.waiting = null;
  $("composer-wrap").hidden = true;
  await api(`/api/conversations/${state.conversation}/messages`, { text });
  poll();
}

async function stop() {
  await api(`/api/conversations/${state.conversation}/stop`, {});
  state.waiting = null;
  poll();
}

function finish() {
  state.ended = true;
  state.waiting = null;
  showView(state.view);
  refreshExperiment();
  loadExperiments();
}

// --- start ---------------------------------------------------------------------------

function submitOnEnter(textarea, submit) {
  textarea.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) submit(event);
  });
}

async function startFromRequest(event) {
  event.preventDefault();
  const request = $("request").value.trim();
  if (!request) return;
  try {
    await startConversation({ request });
    $("request").value = "";
  } catch (error) {
    $("start-error").textContent = error.message;
    $("start-error").hidden = false;
  }
}

async function init() {
  const data = await api("/api/strings");
  Object.assign(strings, data.strings);
  document.documentElement.lang = data.lang;
  for (const node of document.querySelectorAll("[data-t]")) node.textContent = t(node.dataset.t);
  for (const node of document.querySelectorAll("[data-tp]")) node.placeholder = t(node.dataset.tp);
  for (const node of document.querySelectorAll("[data-ta]")) node.setAttribute("aria-label", t(node.dataset.ta));

  $("new-experiment").addEventListener("click", showNew);
  $("start-form").addEventListener("submit", startFromRequest);
  submitOnEnter($("request"), startFromRequest);
  for (const example of document.querySelectorAll(".example")) {
    example.addEventListener("click", () => {
      $("request").value = example.textContent;
      $("request").focus();
    });
  }
  $("composer").addEventListener("submit", send);
  submitOnEnter($("input"), send);
  $("stop").addEventListener("click", stop);
  $("show-chat").addEventListener("click", () => showView("chat"));
  $("show-design").addEventListener("click", () => showView("design"));
  $("show-record").addEventListener("click", () => showView("record"));
  $("show-analysis").addEventListener("click", () => showView("analysis"));
  $("show-baseline").addEventListener("click", () => showView("baseline"));
  $("show-report").addEventListener("click", () => showView("report"));
  $("continue").addEventListener("click", async () => {
    try {
      await startConversation({ spec_id: state.experimentId });
    } catch (error) {
      showView("chat");
      $("messages").append(element("p", "error", error.message));
    }
  });

  await loadExperiments();
  // A reloaded page picks up the conversation that is still running.
  const active = await api("/api/conversations");
  if (active.length === 0) {
    showNew();
    return;
  }
  const last = active[active.length - 1];
  state.conversation = last.conversation;
  state.experimentId = last.spec_id;
  state.after = 0;
  state.ended = false;
  if (state.experimentId) await refreshExperiment();
  showView("chat");
  poll();
}

init();
