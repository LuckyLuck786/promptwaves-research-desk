// The plain-language explanation: one button per language, read-aloud, and the text itself.
// Each language is written by the model on first request and kept with the report.

import { api } from "./api.js";
import { el, skeleton } from "./dom.js";
import { state } from "./state.js";
import { canSpeak, hasVoice, listenButton, stopSpeaking } from "./voice.js";

const spoken = (x) => [x.summary, x.what_the_number_means, x.watch_out, x.disclosure].join(" ");

function readAloud(x, lang) {
  if (!canSpeak || !x) return null;
  if (!hasVoice(lang)) {
    return el("span", { class: "small muted", text: `No ${state.languages[lang]} voice on this device` });
  }
  return listenButton(() => spoken(x), lang);
}

function languageButtons(current, onChoose) {
  return el(
    "div",
    { class: "lang", role: "group", "aria-label": "Explanation language" },
    Object.entries(state.languages).map(([code, label]) =>
      el("button", {
        class: "btn small",
        type: "button",
        text: label,
        lang: code,
        "aria-pressed": String(current === code),
        onclick: () => onChoose(code),
      }),
    ),
  );
}

function header(x, current, onChoose) {
  return el(
    "div",
    { class: "row between" },
    el("h3", { text: "In plain language" }),
    el("div", { class: "lang" }, languageButtons(current, onChoose), readAloud(x, current)),
  );
}

// lang marks the model's text so screen readers switch to the right voice.
function explanationText(x, lang) {
  const labelled = (label, text) => el("p", {}, el("strong", { text: label }), el("span", { lang, text }));
  return [
    el("p", { text: x.summary, lang }),
    labelled("What the number means: ", x.what_the_number_means),
    labelled("Watch out: ", x.watch_out),
    el("p", { class: "small muted", text: x.disclosure }),
  ];
}

export function explainBox(report) {
  const box = el("div", { class: "box" });
  let current = "en";
  const render = (x) => box.replaceChildren(header(x, current, choose), ...explanationText(x, current));
  const fail = (message) =>
    box.replaceChildren(header(null, current, choose), el("p", { class: "status error", text: message }));

  async function choose(code) {
    stopSpeaking();
    current = code;
    if (!report.explanations[code]) {
      box.replaceChildren(skeleton("w80", "w60", "w80"));
      try {
        report.explanations[code] = await api(`/api/explain/${encodeURIComponent(report.ticker)}?lang=${code}`);
      } catch (err) {
        fail(err.message);
        return;
      }
    }
    render(report.explanations[code]);
  }

  if (report.explanations.en) render(report.explanations.en);
  else fail("The plain-language summary could not be written this time. Choose a language to try again.");
  return box;
}
