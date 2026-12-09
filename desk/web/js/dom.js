// Small DOM helpers. All untrusted text is inserted with textContent, never innerHTML.

export const $ = (id) => document.getElementById(id);

// Build an element: props become attributes, except class, text and on* event handlers.
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) node.append(child);
  }
  return node;
}

// Grey placeholder bars shown while a panel loads; screen readers hear "Loading" once.
export const skeleton = (...widths) =>
  el(
    "div",
    { role: "status" },
    el("span", { class: "sr-only", text: "Loading" }),
    el("div", { "aria-hidden": "true" }, widths.map((w) => el("div", { class: `skel ${w}` }))),
  );

// Wide tables scroll inside a labelled, focusable region so keyboard users can scroll them
// and the page itself never scrolls sideways on a phone.
export const dataTable = (label, heads, rows) =>
  el(
    "div",
    { class: "table-wrap", role: "region", "aria-label": label, tabindex: "0" },
    el(
      "table",
      { class: "table" },
      el("caption", { class: "sr-only", text: label }),
      el("thead", {}, el("tr", {}, heads.map((h) => el("th", { scope: "col", text: h })))),
      el("tbody", {}, rows),
    ),
  );

export const badge = (value, extra = "") => el("span", { class: `badge ${extra || value}`, text: value });

export function setStatus(id, message, isError = false) {
  const node = $(id);
  node.textContent = message;
  node.classList.toggle("error", isError);
}
