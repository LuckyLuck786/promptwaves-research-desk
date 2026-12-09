// The paper portfolio: headline figures, holdings, risk limits and stress tests.

import { api } from "./api.js";
import { $, badge, dataTable, el, skeleton } from "./dom.js";
import { inr, pct, signed, tone } from "./format.js";

function figures(p) {
  const pairs = [
    ["Invested", inr(p.invested_inr)],
    ["Cash", inr(p.cash_inr)],
    [`1-day VaR (${pct(p.var_confidence)})`, `${p.var_1d_pct}%`],
    ["4-week VaR (approx.)", `${p.var_20d_pct}%`],
  ];
  return el(
    "div",
    { class: "kv" },
    pairs.map(([k, v]) => el("div", {}, el("span", { class: "k", text: k }), el("span", { class: "v", text: v }))),
  );
}

function holdings(p) {
  if (!p.holdings.length) {
    const why = "No stock has an edge above a coin flip right now, so the paper portfolio stays in cash.";
    return el("p", { class: "small muted", text: why });
  }
  const heads = ["Stock", "Sector", "Beat odds", "Basis", "Weight", "Shares", "Value"];
  const rows = p.holdings.map((h) =>
    el(
      "tr",
      {},
      el("td", { text: h.symbol }),
      el("td", { text: h.sector }),
      el("td", { class: "num", text: pct(h.probability) }),
      el("td", { class: "small", text: h.basis }),
      el("td", { class: "num", text: pct(h.weight, 1) }),
      el("td", { class: "num", text: String(h.shares) }),
      el("td", { class: "num", text: inr(h.value_inr) }),
    ),
  );
  return dataTable("Paper portfolio holdings", heads, rows);
}

function limits(p) {
  const rows = p.limits.map((l) =>
    el(
      "tr",
      {},
      el("td", { text: l.limit }),
      el("td", { class: "num", text: pct(l.max ?? l.min, 0) + (l.min !== undefined ? " min" : " max") }),
      el("td", { class: "num", text: pct(l.actual, 1) }),
      el("td", {}, badge(l.ok ? "within" : "breach", l.ok ? "accepted" : "rejected")),
    ),
  );
  return dataTable("Risk limits, allowed versus actual", ["Limit", "Allowed", "Actual", "Status"], rows);
}

function stressTests(p) {
  const rows = p.stress_tests.map((s) =>
    el(
      "tr",
      {},
      el("td", { text: s.scenario }),
      el("td", { class: `num ${tone(s.pnl_pct)}`, text: `${signed(s.pnl_pct)}%` }),
      el("td", { class: `num ${tone(s.pnl_inr)}`, text: inr(s.pnl_inr) }),
    ),
  );
  const label = "Stress tests: portfolio move and paper profit or loss";
  return dataTable(label, ["Scenario", "Portfolio move", "Paper P&L"], rows);
}

export async function loadPortfolio() {
  const box = $("portfolio");
  box.replaceChildren(skeleton("w80", "lg", "w60"));
  box.setAttribute("aria-busy", "true");
  let p;
  try {
    p = await api("/api/portfolio");
  } catch (err) {
    box.replaceChildren(el("p", { class: "status error", text: err.message }));
    return;
  } finally {
    box.removeAttribute("aria-busy");
  }
  const scaled = "Positions were scaled down to keep the backtested drawdown inside the limit.";
  box.replaceChildren(
    ...[
      figures(p),
      p.scaled_for_drawdown ? el("p", { class: "small", text: scaled }) : null,
      el("h3", { text: "Holdings" }),
      holdings(p),
      el("h3", { text: "Risk limits" }),
      limits(p),
      el("h3", { text: "Stress tests (illustrative scenarios)" }),
      stressTests(p),
    ].filter(Boolean),
  );
}
