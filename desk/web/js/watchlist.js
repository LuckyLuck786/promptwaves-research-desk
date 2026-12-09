// The watchlist table: price, one-day move and the latest forecast for every stock.

import { api } from "./api.js";
import { $, el } from "./dom.js";
import { pct, signed, tone } from "./format.js";
import { state } from "./state.js";

const SKELETON_ROWS = 8;

function row(s, onPick) {
  const current = s.ticker === state.selected;
  return el(
    "tr",
    { class: current ? "selected" : "" },
    el(
      "td",
      {},
      el(
        "button",
        {
          class: "pick",
          type: "button",
          "aria-label": `Research ${s.name}`,
          "aria-current": current ? "true" : null,
          onclick: () => onPick(s.ticker),
        },
        el("span", { class: "sym", text: s.symbol }),
        el("span", { class: "small muted", text: s.sector }),
      ),
    ),
    el("td", { class: "num", text: s.last_close.toLocaleString("en-IN") }),
    el("td", { class: `num ${tone(s.change_1d_pct)}`, text: `${signed(s.change_1d_pct)}%` }),
    el("td", { class: "num", text: s.probability === null ? "-" : pct(s.probability) }),
  );
}

// Load the rows; `onPick(ticker)` runs when a stock is chosen.
export async function loadWatchlist(onPick) {
  const body = $("watch-body");
  if (!state.watch.length) {
    const placeholder = () => el("tr", {}, el("td", { colspan: 4 }, el("div", { class: "skel" })));
    body.replaceChildren(...Array.from({ length: SKELETON_ROWS }, placeholder));
  }
  try {
    state.watch = await api("/api/watchlist");
  } catch (err) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: 4, class: "status error", text: err.message })));
    return;
  }
  body.replaceChildren(...state.watch.map((s) => row(s, onPick)));
}

export function markSelected(ticker) {
  document.querySelectorAll("#watch-body tr").forEach((tr, i) => {
    const isSelected = state.watch[i].ticker === ticker;
    tr.classList.toggle("selected", isSelected);
    const pick = tr.querySelector("button.pick");
    if (isSelected) pick.setAttribute("aria-current", "true");
    else pick.removeAttribute("aria-current");
  });
}
