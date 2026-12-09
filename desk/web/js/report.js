// The analysis report: forecast, explanation, factors, thesis, debate, screened-out items and run details.

import { badge, dataTable, el } from "./dom.js";
import { explainBox } from "./explain.js";
import { pct, rupees, signed, tone } from "./format.js";
import { citeButton, docItem } from "./sources.js";

const AGENTS = [
  ["bull", "Bull: why it could beat the index"],
  ["bear", "Bear: why it could lag"],
  ["skeptic", "Skeptic: risks and weak spots"],
];

const note = (text) => el("p", { class: "small muted", text });

// How the history-only starting point scored on past windows it had not seen.
function trackRecord(r) {
  const p = r.price;
  if (!p.backtest_forecasts) return null;
  const verdict =
    p.backtest_brier < p.coin_flip_brier
      ? "It beat a coin flip."
      : "It did no better than a coin flip, which is why the desk keeps forecasts close to 50%.";
  return note(
    `Track record of that starting point on ${r.symbol}: Brier score ${p.backtest_brier.toFixed(3)} over ` +
      `${p.backtest_forecasts} past windows it had not seen (lower is better; always saying 50% scores ` +
      `${p.coin_flip_brier.toFixed(3)}). ${verdict}`,
  );
}

function costText(u) {
  if (u.cost_inr === undefined) return "";
  const unpriced = u.unpriced_calls ? `, not counting ${u.unpriced_calls} call(s) to unpriced models` : "";
  return ` Cost at list prices: about ${rupees(u.cost_inr)} (US$${u.cost_usd.toFixed(4)})${unpriced}.`;
}

function forecastSection(r) {
  const f = r.forecast;
  const madeAt = new Date(r.generated_at).toLocaleTimeString();
  return el(
    "div",
    { class: "forecast" },
    el("div", { class: `prob ${f.probability >= 0.5 ? "up" : "down"}`, text: pct(f.probability) }),
    el(
      "div",
      {},
      el("p", {}, el("strong", { text: f.statement })),
      note(
        `Starting point: historical base rate ${pct(f.base_rate)} (beat the index in ${r.price.base_rate_wins} ` +
          `of ${r.price.base_rate_windows} past 20-day windows, pulled toward 50%). ` +
          `Evidence moved it to ${pct(f.probability)}.`,
      ),
      trackRecord(r),
      note(`Made ${f.made_on}. Resolves ${f.resolves_on}: check whether ${r.symbol} beat the NIFTY 50 by then.`),
      note(`This run: ${r.usage_totals.calls} model calls.${costText(r.usage_totals)}`),
      r.previous_probability !== null
        ? el("p", { class: "small", text: `Previous run: ${pct(r.previous_probability)}. Now: ${pct(f.probability)}.` })
        : null,
      r.reused
        ? el("p", {
            class: "small",
            text:
              `No evidence has changed since this analysis was made at ${madeAt}, ` +
              "so it is shown again without new model calls.",
          })
        : null,
    ),
  );
}

function factorItem(r, factor, claim) {
  return el(
    "li",
    {},
    el("span", { class: `num ${tone(factor.shift_pp)}`, text: `${signed(factor.shift_pp, 1)} pts` }),
    el(
      "span",
      {},
      claim.claim || factor.claim_id,
      " ",
      citeButton(r, claim.doc_id, claim.match || claim.quote),
      " ",
      badge(factor.trust, "neutral"),
      el("span", { class: "small muted", text: ` ${factor.why}` }),
    ),
  );
}

function factorsSection(r, claimsById) {
  return el(
    "div",
    { class: "box" },
    el("h3", { text: "Why this number" }),
    note(
      "The judge picks verified claims and weights them. " +
        "The desk, not the model, turns them into a probability with capped steps.",
    ),
    el(
      "ul",
      { class: "factors" },
      r.forecast.factors.map((x) => factorItem(r, x, claimsById[x.claim_id] || {})),
    ),
  );
}

function claimCard(r, c) {
  return el(
    "div",
    { class: `claim ${c.verified ? "" : "discarded"}` },
    c.target_claim_id ? el("span", { class: "small muted", text: `Rebuts ${c.target_claim_id}: ` }) : null,
    el("span", { text: `${c.id}. ${c.claim} ` }),
    c.verified
      ? citeButton(r, c.doc_id, c.match || c.quote)
      : el("span", { class: "why", text: `Discarded: ${c.reason}` }),
  );
}

function debateSection(r) {
  const all = [...r.claims, ...r.rebuttals];
  const column = ([agent, title]) =>
    el(
      "div",
      { class: "col" },
      el("h4", { text: title }),
      all.filter((c) => c.agent === agent).map((c) => claimCard(r, c)),
    );
  return [
    el("h3", { text: `Debate: ${r.counts.verified} of ${r.counts.claims} claims verified against their sources` }),
    el("div", { class: "debate" }, AGENTS.map(column)),
  ];
}

function evidenceSection(r) {
  const keptOut = r.evidence.filter((d) => d.verdict !== "accepted");
  const rows = r.evidence.map((d) =>
    el(
      "tr",
      {},
      el("td", {}, citeButton(r, d.id, "")),
      el("td", { text: d.title }),
      el("td", { class: "small", text: d.source_name }),
      el("td", {}, badge(d.trust, "neutral")),
      el("td", {}, badge(d.verdict)),
    ),
  );
  return [
    el("h3", { text: `Kept out of the analysis (${keptOut.length})` }),
    keptOut.length ? el("ul", { class: "feed-list" }, keptOut.map(docItem)) : note("Nothing was held or rejected."),
    el(
      "details",
      { class: "box" },
      el("summary", { text: `All evidence (${r.counts.documents} documents, ${r.counts.accepted} used)` }),
      dataTable("All evidence with trust and screening verdict", ["Id", "Title", "Source", "Trust", "Verdict"], rows),
    ),
  ];
}

function usageLine(x) {
  const after = x.skipped && x.skipped.length ? ` (after ${x.skipped.join(", ")})` : "";
  return `${x.role}: ${x.provider} ${x.model}, ${x.input_tokens}+${x.output_tokens} tokens, ${x.seconds}s${after}`;
}

function runDetails(r) {
  const u = r.usage_totals;
  const models = Object.entries(r.models)
    .map(([provider, chain]) => `${provider} ${chain}`)
    .join(", ");
  const removed = r.guardrail_removed.length;
  return el(
    "details",
    { class: "box" },
    el("summary", { text: "Run details: models, cost and warnings" }),
    el("p", {
      class: "small",
      text:
        `Models: ${models}. ${u.calls} model calls, ${u.input_tokens.toLocaleString()} input and ` +
        `${u.output_tokens.toLocaleString()} output tokens, ${u.fallbacks} provider fallbacks.${costText(u)}`,
    }),
    el("ul", { class: "small" }, r.usage.map((x) => el("li", { text: usageLine(x) }))),
    removed
      ? el("p", { class: "small", text: `Guardrails removed ${removed} sentence(s) with promissory language.` })
      : null,
    r.warnings.length
      ? el("ul", { class: "small" }, r.warnings.map((w) => el("li", { class: "down", text: w })))
      : null,
  );
}

function changedSection(r) {
  if (!r.what_changed) return null;
  return el(
    "div",
    { class: "box", role: "note" },
    el("h3", { text: "What changed since the last run" }),
    el("p", { text: r.what_changed }),
  );
}

function thesisSection(r) {
  return el(
    "div",
    { class: "box" },
    el("h3", { text: "Desk thesis" }),
    el("p", { text: r.thesis }),
    r.key_risks.length ? el("ul", {}, r.key_risks.map((k) => el("li", { text: k }))) : null,
  );
}

// Every part of the report, in reading order, ready to place in the page.
export function renderReport(r) {
  const claimsById = Object.fromEntries([...r.claims, ...r.rebuttals].map((c) => [c.id, c]));
  return [
    forecastSection(r),
    changedSection(r),
    explainBox(r),
    factorsSection(r, claimsById),
    thesisSection(r),
    ...debateSection(r),
    ...evidenceSection(r),
    runDetails(r),
    note(r.disclosure),
  ].filter(Boolean);
}
