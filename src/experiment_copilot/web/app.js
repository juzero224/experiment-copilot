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

// Several design conversations can run on the server at once; the chat view shows one:
// the running conversation of the experiment on screen, or its past conversation to read.
const state = {
  experimentId: null, // the folder on screen
  experiment: null, // its last loaded data
  live: [], // conversations running on the server: {conversation, spec_id, title}
  conversation: null, // the running conversation in the chat view, if any
  chatId: null, // its experiment (null until a new design is first saved)
  generation: 0, // changes whenever the chat view changes conversation
  after: 0, // its events already shown
  waiting: null, // "message", "confirm" or null
  ended: true,
  polling: null, // the generation being polled
  view: "start",
  visit: 0, // changes whenever another experiment or conversation is opened
  loading: false, // an experiment is being opened
  wanted: null, // a view picked while it was being opened
  followUp: null, // {id, title}: the earlier experiment of a follow-up design (D-77)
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
const liveFor = (id) => (id ? state.live.find((chat) => chat.spec_id === id) : undefined);
const DOCUMENTS = ["design", "record", "report"];
const VIEWS = ["flow", "chat", "design", "record", "analysis", "baseline", "report", "dashboard"];
const HTML_OF = { design: "design_html", record: "conversation_html", report: "report_html" };

// --- views -----------------------------------------------------------------------

function showView(view) {
  state.view = view;
  $("start").hidden = view !== "start";
  $("chat").hidden = view !== "chat";
  $("document").hidden = !DOCUMENTS.includes(view);
  $("analysis").hidden = view !== "analysis" && view !== "baseline";
  $("dashboard").hidden = view !== "dashboard";
  $("flow").hidden = view !== "flow";
  $("topbar").hidden = view === "start";
  $("composer-wrap").hidden = !(view === "chat" && state.waiting === "message");
  showButtons();
  if (DOCUMENTS.includes(view)) showDocument(view);
  if (view === "analysis") showAnalysis(); // analysis.js
  if (view === "baseline") showBaseline(); // analysis.js
  if (view === "dashboard") showDashboard(); // dashboard.js (D-75)
  if (view === "flow") showFlow(); // flow.js (D-77)
  if (view === "chat" && state.waiting === "message") $("input").focus();
}

function showButtons() {
  const live = Boolean(liveFor(state.experimentId)); // its spec may still change
  const said = state.experiment?.conversation_events?.length > 0;
  $("show-chat").hidden = !(running() || live || said);
  $("show-flow").hidden = state.experimentId === null;
  $("show-design").hidden = state.experimentId === null;
  $("show-record").hidden = state.experimentId === null;
  $("show-analysis").hidden = !state.experiment?.analyzable || live;
  $("show-baseline").hidden = !state.experiment?.baseline || live;
  $("show-report").hidden = !state.experiment?.report_html;
  $("show-dashboard").hidden = !state.experiment?.dashboard || live;
  $("continue").hidden = state.experimentId === null || live;
  for (const name of VIEWS) {
    // The view on screen is marked in words for screen readers and by weight and line (D-74).
    if (state.view === name) $(`show-${name}`).setAttribute("aria-current", "page");
    else $(`show-${name}`).removeAttribute("aria-current");
  }
}

function showList(open) {
  // In a narrow window the experiment list folds under its button (D-74).
  document.querySelector(".sidebar").classList.toggle("open", open);
  $("side-toggle").setAttribute("aria-expanded", String(open));
}

function showDocument(view) {
  const doc = $("doc");
  const data = state.experiment;
  doc.replaceChildren();
  $("toc-list").replaceChildren();
  if (!data) return;
  const html = data[HTML_OF[view]];
  if (html) doc.innerHTML = html; // built and escaped by markdown_html on the server
  else doc.append(element("p", "empty", t("Nothing recorded yet.")));
  if (html && view === "report") window.expcopilotReport?.(doc); // report.js (D-66)
  if (html && view === "design") doc.prepend(designFiles(data));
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

// The document as a file: Markdown, or one HTML file made for printing (D-84).
function designFiles(data) {
  const row = element("div", "doc-files");
  const files = [
    ["Download Markdown", "md", data.design_md, "text/markdown"],
    ["Download HTML", "html", data.design_page, "text/html"],
  ];
  for (const [label, ending, content, type] of files) {
    const button = element("button", "pill", t(label));
    button.type = "button";
    button.addEventListener("click", () => {
      const link = element("a");
      link.href = URL.createObjectURL(new Blob([content], { type: `${type};charset=utf-8` }));
      link.download = `${data.id}-design.${ending}`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    });
    row.append(button);
  }
  row.append(element("span", "", t("The HTML file has a print button.")));
  return row;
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
  const [items, live] = await Promise.all([api("/api/experiments"), api("/api/conversations")]);
  state.live = live;
  const list = $("experiments");
  list.replaceChildren();
  for (const chat of live.filter((c) => !c.spec_id)) {
    // A new design not saved yet: its request stands for it.
    const shown = chat.conversation === state.conversation && state.experimentId === null;
    const button = element("button", shown ? "side-item selected" : "side-item");
    button.type = "button";
    button.append(element("span", "side-title", chat.title || t("New experiment")));
    button.append(element("span", "side-status live", t("In conversation")));
    button.addEventListener("click", () => openConversation(chat.conversation, chat.title));
    list.append(button);
  }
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
    else if (liveFor(item.id)) button.append(element("span", "side-status live", t("In conversation")));
    else if (item.status === "designed") button.append(element("span", "side-status designed", item.status_label));
    button.addEventListener("click", () => openExperiment(item.id));
    list.append(button);
  }
  if (state.view !== "start") showButtons();
}

function navigate() {
  // A slower opening that started before this one is then left alone.
  state.visit += 1;
  state.loading = false;
  state.wanted = null;
}

async function openExperiment(id, view) {
  navigate();
  const visit = state.visit;
  state.loading = true;
  const data = await api(`/api/experiments/${encodeURIComponent(id)}`);
  if (visit !== state.visit) return; // something else was opened meanwhile
  state.loading = false;
  state.experiment = data;
  state.experimentId = id;
  if (state.chatId !== id || !running()) detach(); // that conversation goes on on the server
  showHeader(data.title, data.status, data.status_label);
  const fallback = view ?? (liveFor(id) ? "chat" : "flow"); // the flow first (D-77)
  let next = state.wanted ?? fallback; // a view picked while it was opening
  state.wanted = null;
  showButtons();
  if ($(`show-${next}`).hidden) next = fallback;
  if (next === "chat") await showChat();
  else showView(next);
  loadExperiments();
}

function go(view) {
  // The views of the experiment on screen; while another one opens, its own views wait.
  if (state.loading) state.wanted = view;
  else if (view === "chat") showChat();
  else showView(view);
}

async function refreshExperiment() {
  if (!state.experimentId) return;
  state.experiment = await api(`/api/experiments/${encodeURIComponent(state.experimentId)}`);
  showHeader(state.experiment.title, state.experiment.status, state.experiment.status_label);
  showView(state.view); // the analysis and report buttons depend on the experiment
}

// --- conversation --------------------------------------------------------------------

async function showChat() {
  // The experiment's running conversation, or its past one to read (D-70).
  const live = liveFor(state.experimentId);
  if (live && state.conversation !== live.conversation) attach(live.conversation, state.experimentId);
  else if (!live && !running()) showHistory();
  showView("chat");
}

function showHistory() {
  detach();
  const events = state.experiment?.conversation_events ?? [];
  for (const event of events) show(event, false);
  if (events.length === 0) $("messages").append(element("p", "empty", t("Nothing recorded yet.")));
}

function openConversation(cid, title) {
  navigate();
  state.experimentId = null;
  state.experiment = null;
  showHeader(title, "", "");
  if (state.conversation !== cid) attach(cid, null);
  showView("chat");
  loadExperiments();
}

function attach(cid, specId) {
  state.conversation = cid;
  state.chatId = specId;
  state.generation += 1;
  state.after = 0;
  state.waiting = null;
  state.ended = false;
  $("messages").replaceChildren();
  poll();
}

function detach() {
  state.conversation = null;
  state.chatId = null;
  state.generation += 1;
  state.waiting = null;
  state.ended = true;
  $("thinking").hidden = true;
  $("messages").replaceChildren();
}

function showNew(followUp = null) {
  navigate();
  detach();
  state.experimentId = null;
  state.experiment = null;
  // A follow-up names its earlier experiment above the request (D-77).
  state.followUp = followUp;
  $("follow-up").hidden = !followUp;
  $("follow-up-name").textContent = followUp ? followUp.title : "";
  $("start-error").hidden = true;
  showView("start");
  $("request").focus();
  loadExperiments();
  loadLlm(); // llm.js (D-79)
}

async function startConversation(body) {
  navigate();
  // Continuing an experiment that is already being talked about opens that conversation.
  const live = liveFor(body.spec_id);
  const cid = live ? live.conversation : (await api("/api/conversations", body)).conversation;
  if (!state.experimentId) showHeader(body.request, "", "");
  attach(cid, body.spec_id ?? null);
  showView("chat");
  loadExperiments();
}

async function poll() {
  const generation = state.generation;
  if (state.conversation === null || state.polling === generation) return;
  state.polling = generation;
  const mine = () => state.generation === generation; // the chat view has not moved on
  const cid = state.conversation;
  $("thinking").hidden = false;
  $("composer-wrap").hidden = true;
  try {
    for (;;) {
      const data = await api(`/api/conversations/${cid}/events?after=${state.after}`);
      if (!mine()) return; // it goes on waiting on the server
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
    if (mine()) {
      $("thinking").hidden = true;
      $("messages").append(element("p", "error", error.message));
    }
  } finally {
    if (state.polling === generation) state.polling = null;
  }
}

function show(event, dim = true) {
  const messages = $("messages");
  const before = messages.childElementCount;
  if (event.type === "user") {
    if (event.relayed) messages.append(element("p", "relayed", t("Relayed by an AI assistant")));
    messages.append(element("div", "msg user", event.text));
    settleChoices(event.text); // choices.js (D-81)
  } else if (event.type === "copilot") {
    const reply = element("div", "msg copilot");
    reply.innerHTML = event.html; // the model's Markdown, escaped by markdown_html
    messages.append(reply);
  } else if (event.type === "choices") {
    const reply = element("div", "msg copilot");
    reply.innerHTML = event.html; // as above
    messages.append(reply, choicesCard(event)); // choices.js (D-81)
  } else if (event.type === "table") {
    messages.append(computedTable(event));
  } else if (event.type === "confirm") {
    messages.append(confirmCard(event));
  } else if (event.type === "answer") {
    const answer = `${t("Confirm this design?")} ${event.confirmed ? t("yes") : t("no")}`;
    messages.append(element("p", "system", event.reason ? `${answer}. ${event.reason}` : answer));
    for (const part of document.querySelectorAll(".confirm .actions, .confirm .reason-box")) part.remove();
  } else if (event.type === "saved") {
    const first = state.chatId !== event.spec_id;
    state.chatId = event.spec_id;
    if (state.experimentId === null || state.experimentId === event.spec_id) {
      state.experimentId = event.spec_id; // a new design: its folder exists now
      refreshExperiment();
    }
    if (first) loadExperiments();
  } else if (event.type === "ended") {
    settleChoices();
    messages.append(element("p", "system ended", event.message));
    // The plan's limit was reached: where to see it comes first (llm.js, D-79).
    if (llm.data && event.message.includes(llm.data.usage)) messages.append(usageLink("pill dark usage"));
    if (event.spec_id) state.chatId = event.spec_id;
    if (event.spec_id && state.experimentId === null) state.experimentId = event.spec_id;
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
  if (dim && (event.earlier || event.type === "record")) {
    for (const node of [...messages.children].slice(before)) node.classList.add("earlier");
  }
  if (state.view !== "chat") return;
  // Options can be taller than the window: start reading at the message above them (D-81).
  if (event.type === "choices") messages.children[before].scrollIntoView({ block: "start" });
  else messages.lastElementChild?.scrollIntoView({ block: "end" });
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
  const text = [...pickedLabels(), $("input").value.trim()].filter(Boolean).join("\n"); // choices.js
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
  loadLlm(); // it may have ended because the sign-in did
}

async function continueDesign() {
  try {
    await startConversation({ spec_id: state.experimentId });
  } catch (error) {
    showView("chat");
    $("messages").append(element("p", "error", error.message));
  }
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
    const follows = state.followUp ? { follows: state.followUp.id } : {};
    await startConversation({ request, ...follows });
    $("request").value = "";
    state.followUp = null;
    $("follow-up").hidden = true;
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

  $("new-experiment").addEventListener("click", () => {
    showList(false);
    showNew();
  });
  $("side-toggle").addEventListener("click", () => showList($("side-toggle").getAttribute("aria-expanded") !== "true"));
  $("experiments").addEventListener("click", (event) => {
    if (event.target.closest(".side-item")) showList(false);
  });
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
  for (const view of VIEWS) {
    $(`show-${view}`).addEventListener("click", () => go(view));
  }
  $("continue").addEventListener("click", continueDesign);
  $("follow-up-clear").addEventListener("click", () => {
    state.followUp = null;
    $("follow-up").hidden = true;
    $("request").focus();
  });

  await loadExperiments();
  loadLlm(); // llm.js (D-79)
  // The demo screen (demo/build.py, D-78) cannot start a design: it opens an example.
  if (data.demo) {
    await openExperiment(data.demo.open);
    return;
  }
  // A reloaded page picks up the last conversation still running; the others are in the list.
  if (state.live.length === 0) {
    showNew();
    return;
  }
  const last = state.live[state.live.length - 1];
  if (last.spec_id) await openExperiment(last.spec_id, "chat");
  else openConversation(last.conversation, last.title);
}

// The scripts after this one (flow.js, llm.js, ...) are needed too, and over a slow line the
// data can arrive before them: start once the whole page is in.
document.addEventListener("DOMContentLoaded", init);
