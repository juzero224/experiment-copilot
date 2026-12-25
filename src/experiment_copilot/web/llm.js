// The AI connection (docs/IMPLEMENTATION_PLAN.md §4.6, D-79): which one is used (the
// ChatGPT plan or an API key), signing in with ChatGPT, and disconnecting. The sign-in
// itself happens on OpenAI's page in the browser; this only shows what the server says.
"use strict";

const LLM_POLL_MS = 2000; // while a sign-in waits in the browser
const llm = { data: null, timer: null };

async function loadLlm() {
  try {
    llm.data = await api("/api/llm");
  } catch {
    llm.data = null; // the demo screen has no server: show nothing (D-78)
  }
  clearTimeout(llm.timer);
  if (llm.data?.signing_in) llm.timer = setTimeout(loadLlm, LLM_POLL_MS);
  drawLlm();
}

async function llmAction(action) {
  try {
    llm.data = await api(`/api/llm/${action}`, {});
  } catch (error) {
    llm.data = { ...llm.data, error: error.message };
  }
  clearTimeout(llm.timer);
  if (llm.data?.signing_in) llm.timer = setTimeout(loadLlm, LLM_POLL_MS);
  drawLlm();
}

function signInButton() {
  const button = element("button", "pill dark", t("Continue with ChatGPT"));
  button.type = "button";
  button.dataset.oaiSiwcButton = "";
  button.addEventListener("click", () => llmAction("login"));
  return button;
}

function usageLink(className = "") {
  const link = element("a", className, t("Manage usage"));
  link.href = llm.data.usage;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function signingIn() {
  // The server opened the system browser; the link is for when no page opened.
  const line = element("p", "llm-line", `${t("Sign in to ChatGPT in the page that opened.")} `);
  const link = element("a", "", t("Open it again"));
  link.href = llm.data.url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  line.append(link);
  return line;
}

function drawLlm() {
  const data = llm.data;
  const side = $("llm");
  side.hidden = !data;
  side.replaceChildren();
  drawStartLlm(data);
  const onPlan = data?.kind === "chatgpt" && !data.ended;
  for (const note of document.querySelectorAll(".llm-note")) {
    note.hidden = !onPlan;
    note.replaceChildren();
    if (onPlan) note.append(`${t("Using ChatGPT plan")} · `, usageLink());
  }
  drawPlanNotice(onPlan);
  if (!data) return;

  const names = { chatgpt: "ChatGPT plan", api_key: "OpenAI API key", none: "No AI connected" };
  side.append(element("p", "llm-name", t(names[data.kind])));
  if (data.email) side.append(element("p", "llm-line", data.email));
  if (data.ended) side.append(element("p", "llm-line", t("The sign-in has ended. Sign in again.")));
  if (data.signing_in) side.append(signingIn());
  else if (data.kind !== "chatgpt" || data.ended) side.append(signInButton());
  if (data.kind === "chatgpt") {
    const row = element("p", "llm-line");
    const leave = element("button", "link", t("Disconnect"));
    leave.type = "button";
    leave.addEventListener("click", () => llmAction("logout"));
    row.append(usageLink(), " · ", leave);
    side.append(row);
  }
  if (data.message) side.append(element("p", "llm-line", data.message));
  if (data.error) side.append(element("p", "llm-line error", data.error));
}

function drawStartLlm(data) {
  // Without any AI a design conversation cannot start: say so before the user types.
  const box = $("start-llm");
  box.hidden = data?.kind !== "none";
  box.replaceChildren();
  if (box.hidden) return;
  box.append(
    element("p", "hint", t("The design conversation needs an AI. Use your ChatGPT plan, or set OPENAI_API_KEY and restart.")),
    data.signing_in ? signingIn() : signInButton(),
  );
}

function drawPlanNotice(onPlan) {
  // Said once in this browser, the first time the plan is used.
  const notice = $("llm-notice");
  const seen = "expcopilot-plan-notice";
  notice.hidden = !onPlan || localStorage.getItem(seen) !== null;
  notice.replaceChildren();
  if (notice.hidden) return;
  const close = element("button", "pill", t("Got it"));
  close.type = "button";
  close.addEventListener("click", () => {
    localStorage.setItem(seen, "1");
    notice.hidden = true;
  });
  const said = "You're using your ChatGPT plan. The conversation and the AI interpretation count toward its usage.";
  notice.append(element("span", "", t(said)), close);
}
