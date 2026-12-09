// The live feed: the submission form with its own field errors, Market Shock samples and the screened items.

import { api } from "./api.js";
import { $, el, setStatus } from "./dom.js";
import { SHOCK_SAMPLES } from "./samples.js";
import { docItem } from "./sources.js";

const MARKET = "MARKET";
const FIELDS = ["f-title", "f-source", "f-url"];
// Plain messages for the checks each field can fail; anything else falls back to the browser's message.
const MESSAGES = {
  "f-title": { valueMissing: "Enter a headline.", tooShort: "Use at least 3 characters for the headline." },
  "f-source": { valueMissing: "Enter where this came from, such as Reserve Bank of India or WhatsApp forward." },
  "f-url": { typeMismatch: "Enter a full link starting with https://, or leave it empty." },
};

function fieldError(input) {
  if (input.validity.valid) return "";
  const own = MESSAGES[input.id] || {};
  const failed = Object.keys(own).find((check) => input.validity[check]);
  return failed ? own[failed] : input.validationMessage;
}

// The message sits in the element the field's aria-describedby points to, so screen readers read it with the field.
function showFieldError(input, message) {
  $(`${input.id}-error`).textContent = message;
  if (message) input.setAttribute("aria-invalid", "true");
  else input.removeAttribute("aria-invalid");
}

function validate() {
  const invalid = [];
  for (const id of FIELDS) {
    const input = $(id);
    const message = fieldError(input);
    showFieldError(input, message);
    if (message) invalid.push(input);
  }
  if (invalid.length) invalid[0].focus();
  return invalid.length === 0;
}

export async function loadFeed() {
  try {
    const items = await api("/api/feed");
    const empty = [el("li", { class: "muted", text: "No items yet." })];
    const cards = items.length ? items.slice().reverse().map(docItem) : empty;
    $("feed-list").replaceChildren(...cards);
  } catch (err) {
    $("feed-list").replaceChildren(el("li", { class: "status error", text: err.message }));
  }
}

async function submitFeed(event) {
  event.preventDefault();
  if (!validate()) return;
  const form = event.target;
  const data = Object.fromEntries(new FormData(form).entries());
  setStatus("feed-status", "Screening the item...");
  try {
    const doc = await api("/api/feed", { method: "POST", body: JSON.stringify(data) });
    const reason = doc.flags[doc.flags.length - 1] || doc.verdict;
    setStatus("feed-status", `${doc.id}: ${reason}`, doc.verdict === "rejected");
    form.reset();
    loadFeed();
  } catch (err) {
    setStatus("feed-status", err.message, true);
  }
}

function loadSample(form, sample) {
  for (const name of ["ticker", "title", "body", "source_name", "url"]) form.elements[name].value = sample[name];
  FIELDS.forEach((id) => showFieldError($(id), ""));
  setStatus("feed-status", `Sample loaded. It tests ${sample.tests} Press Add to feed to screen it.`);
}

export function initFeedForm() {
  const form = $("feed-form");
  form.addEventListener("submit", submitFeed);
  for (const id of FIELDS) {
    const input = $(id);
    input.addEventListener("input", () => {
      if (input.hasAttribute("aria-invalid")) showFieldError(input, fieldError(input));
    });
  }
  $("samples").replaceChildren(
    ...SHOCK_SAMPLES.map((sample) =>
      el("button", { class: "btn small", type: "button", text: sample.label, onclick: () => loadSample(form, sample) }),
    ),
  );
}

// The "Applies to" choices: the whole market, then every watchlist stock.
export function fillTickerOptions(watch) {
  const select = $("f-ticker");
  if (select.options.length) return;
  select.append(
    el("option", { value: MARKET, text: "Whole market (macro news)" }),
    ...watch.map((s) => el("option", { value: s.ticker, text: `${s.symbol} (${s.name})` })),
  );
}
