// Source documents: citation buttons, the source dialog and the document cards in the feed.

import { $, badge, el } from "./dom.js";
import { findQuote } from "./quote.js";

let returnFocusTo = null;

export function citeButton(report, docId, quote) {
  return el("button", {
    class: "cite",
    type: "button",
    text: docId,
    "aria-label": `Show source ${docId}`,
    onclick: () => openDoc(report, docId, quote),
  });
}

// Show a source with the cited words highlighted. Focus returns to the citation when it closes.
function openDoc(report, docId, quote) {
  const d = report.evidence.find((x) => x.id === docId);
  if (!d) return;
  returnFocusTo = document.activeElement;
  $("doc-title").textContent = `${d.id}: ${d.title}`;
  $("doc-meta").textContent =
    `${d.source_name} · ${d.published_at || "undated"} · trust: ${d.trust} · verdict: ${d.verdict}`;
  const text = $("doc-text");
  const span = findQuote(d.text, quote);
  if (span) {
    text.replaceChildren(d.text.slice(0, span[0]), el("mark", { text: d.text.slice(...span) }), d.text.slice(span[1]));
  } else {
    text.textContent = d.text;
  }
  const link = $("doc-link");
  link.hidden = !d.url;
  if (d.url) link.href = d.url;
  $("doc-dialog").showModal();
}

export function initSourceDialog() {
  const dialog = $("doc-dialog");
  $("doc-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => returnFocusTo?.focus());
}

export function docItem(d) {
  return el(
    "li",
    {},
    el("div", { class: "row between" }, el("strong", { text: `${d.id}: ${d.title}` }), badge(d.verdict)),
    el("div", { class: "small muted", text: `${d.source_name}${d.url ? ` · ${d.url}` : ""} · trust: ${d.trust}` }),
    el("ul", { class: "small flags" }, d.flags.map((x) => el("li", { text: x }))),
  );
}
