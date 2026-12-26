// Questions with options to pick from (docs/IMPLEMENTATION_PLAN.md §4.5, D-81): each option
// says what it is, why it is good and what it costs, and a method also what it measures. Picking one and sending it sends its
// label as the user's own message; the message box still takes any other answer.
"use strict";

let choiceGroups = 0; // radio names must not repeat on the page

function choicesCard(event) {
  const card = element("section", "card picks");
  for (const question of event.questions) card.append(choiceQuestion(question));
  const send = element("button", "pill dark", t("Answer with my picks"));
  send.type = "button";
  send.disabled = true;
  send.addEventListener("click", () => $("composer").requestSubmit());
  card.addEventListener("change", () => {
    send.disabled = !card.querySelector("input:checked:not([value=''])");
  });
  card.append(send);
  if (event.earlier) closeChoices(card); // from an earlier run (D-70)
  else $("input").placeholder = t("Add a note, or write your own answer");
  return card;
}

function choiceQuestion(question) {
  const group = element("fieldset", "pick-question");
  group.append(element("legend", "", question.question));
  const name = `choice-${(choiceGroups += 1)}`;
  for (const [index, option] of question.options.entries()) {
    const body = element("span", "option-body");
    const title = element("span", "option-title", option.label);
    if (index + 1 === question.recommended) title.append(element("span", "badge", t("Recommended")));
    body.append(title, element("span", "", option.what));
    if (option.measures) body.append(choiceReason(t("Measures"), option.measures)); // D-82
    body.append(choiceReason(t("Good"), option.good), choiceReason(t("Trade-off"), option.catch));
    group.append(choiceOption(name, option.label, body));
  }
  const own = choiceOption(name, "", element("span", "option-title", t("Write my own answer")));
  own.classList.add("own");
  own.addEventListener("click", () => $("input").focus());
  group.append(own);
  return group;
}

function choiceOption(name, value, body) {
  const option = element("label", "option");
  const radio = element("input");
  Object.assign(radio, { type: "radio", name, value });
  option.append(radio, body);
  return option;
}

function choiceReason(label, words) {
  const line = element("span", "option-reason");
  line.append(element("b", "", label), document.createTextNode(` ${words}`));
  return line;
}

function pickedLabels() {
  const radios = document.querySelectorAll("#messages .picks:not(.closed) input:checked");
  return [...radios].map((radio) => radio.value).filter(Boolean);
}

function closeChoices(card) {
  card.classList.add("closed");
  for (const part of card.querySelectorAll(".own, button")) part.remove();
  for (const radio of card.querySelectorAll("input")) radio.disabled = true;
  $("input").placeholder = t("Reply to Copilot");
}

function settleChoices(text = "") {
  // The user answered (or the conversation ended): show what was picked, take no more picks.
  const card = [...document.querySelectorAll("#messages .picks")].at(-1);
  if (!card || card.dataset.settled) return;
  card.dataset.settled = "yes";
  const lines = text.split("\n");
  for (const radio of card.querySelectorAll("input")) radio.checked = radio.value !== "" && lines.includes(radio.value);
  closeChoices(card);
}
