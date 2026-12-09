"use strict";
// All untrusted text is inserted with textContent, never innerHTML.

const MARKET = "MARKET";
const AGENTS = [
  ["bull", "Bull: why it could beat the index"],
  ["bear", "Bear: why it could lag"],
  ["skeptic", "Skeptic: risks and weak spots"],
];
const state = { selected: null, reports: {}, watch: [] };
const $ = (id) => document.getElementById(id);

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) node.append(c);
  return node;
}

async function api(path, options = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...options });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join("; ") : body.detail;
    throw new Error(detail || `Request failed (${res.status})`);
  }
  return body;
}

const pct = (x, digits = 0) => `${(x * 100).toFixed(digits)}%`;
const signed = (x, digits = 2) => `${x > 0 ? "+" : ""}${x.toFixed(digits)}`;
const inr = (x) => `Rs ${Number(x).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
const tone = (x) => (x > 0 ? "up" : x < 0 ? "down" : "");
const skeleton = (...widths) => el("div", { role: "status" }, el("span", { class: "sr-only", text: "Loading" }),
  el("div", { "aria-hidden": "true" }, widths.map((w) => el("div", { class: `skel ${w}` }))));
// Wide tables scroll inside a labelled, focusable region so keyboard users can scroll them
// and the page itself never scrolls sideways on a phone.
const dataTable = (label, heads, rows) => el("div", { class: "table-wrap", role: "region", "aria-label": label, tabindex: "0" },
  el("table", { class: "table" }, el("caption", { class: "sr-only", text: label }),
    el("thead", {}, el("tr", {}, heads.map((h) => el("th", { scope: "col", text: h })))), el("tbody", {}, rows)));
const badge = (value, extra = "") => el("span", { class: `badge ${extra || value}`, text: value });

function setStatus(id, message, isError = false) {
  const node = $(id);
  node.textContent = message;
  node.classList.toggle("error", isError);
}

// Read text aloud with the browser's own speech engine. Nothing is sent anywhere.
const VOICE_LOCALES = { en: "en-IN", hi: "hi-IN" };
const canSpeak = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;

function listenButton(getText, lang) {
  const button = el("button", { class: "btn small", type: "button", "aria-pressed": "false", text: "Listen" });
  const stop = () => { speechSynthesis.cancel(); button.textContent = "Listen"; button.setAttribute("aria-pressed", "false"); };
  button.addEventListener("click", () => {
    if (button.getAttribute("aria-pressed") === "true") { stop(); return; }
    speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(getText());
    utterance.lang = VOICE_LOCALES[lang] || lang;
    const voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-").startsWith(utterance.lang.slice(0, 2)));
    if (voice) utterance.voice = voice;
    utterance.onend = stop;
    utterance.onerror = stop;
    button.textContent = "Stop";
    button.setAttribute("aria-pressed", "true");
    speechSynthesis.speak(utterance);
  });
  return button;
}

// ---- watchlist -----------------------------------------------------------
async function loadWatchlist() {
  const body = $("watch-body");
  if (!state.watch.length) {
    body.replaceChildren(...Array.from({ length: 8 }, () => el("tr", {}, el("td", { colspan: 4 }, el("div", { class: "skel" })))));
  }
  try {
    state.watch = await api("/api/watchlist");
  } catch (err) {
    body.replaceChildren(el("tr", {}, el("td", { colspan: 4, class: "status error", text: err.message })));
    return;
  }
  body.replaceChildren(...state.watch.map((s) => el("tr", { class: s.ticker === state.selected ? "selected" : "" },
    el("td", {}, el("button", { class: "pick", type: "button", onclick: () => select(s.ticker), "aria-label": `Research ${s.name}`,
      "aria-current": s.ticker === state.selected ? "true" : null },
      el("span", { class: "sym", text: s.symbol }), el("span", { class: "small muted", text: s.sector }))),
    el("td", { class: "num", text: s.last_close.toLocaleString("en-IN") }),
    el("td", { class: `num ${tone(s.change_1d_pct)}`, text: `${signed(s.change_1d_pct)}%` }),
    el("td", { class: "num", text: s.probability === null ? "-" : pct(s.probability) }),
  )));
  const select_ = $("f-ticker");
  if (!select_.options.length) {
    select_.append(el("option", { value: MARKET, text: "Whole market (macro news)" }),
      ...state.watch.map((s) => el("option", { value: s.ticker, text: `${s.symbol} (${s.name})` })));
  }
}

async function select(ticker) {
  state.selected = ticker;
  const s = state.watch.find((w) => w.ticker === ticker);
  $("analysis-h").textContent = `${s.name} (${s.symbol})`;
  $("analysis-sub").textContent = `${s.sector} · last close Rs ${s.last_close.toLocaleString("en-IN")} on ${s.last_date} · 20-day ${signed(s.return_20d_pct)}% vs NIFTY 50 ${signed(s.index_20d_pct)}%`;
  $("run").disabled = false;
  document.querySelectorAll("#watch-body tr").forEach((tr, i) => {
    const isSelected = state.watch[i].ticker === ticker;
    tr.classList.toggle("selected", isSelected);
    const pick = tr.querySelector("button.pick");
    if (isSelected) pick.setAttribute("aria-current", "true"); else pick.removeAttribute("aria-current");
  });
  if (canSpeak) speechSynthesis.cancel();
  setStatus("status", "");
  if (!state.reports[ticker]) {
    try { state.reports[ticker] = await api(`/api/report/${encodeURIComponent(ticker)}`); }
    catch (err) { if (!err.message.startsWith("No analysis yet")) setStatus("status", err.message, true); }
  }
  if (state.reports[ticker]) renderReport(state.reports[ticker]);
  else $("report").replaceChildren(el("p", { class: "muted", text: "No analysis yet. Run one to see the debate, the forecast and every source." }));
  $("analysis").focus();
}

async function runAnalysis() {
  const ticker = state.selected;
  const button = $("run");
  button.disabled = true;
  setStatus("status", "Researching: three agents are debating the evidence and a judge is weighing them. This takes about 30 to 60 seconds.");
  $("report").replaceChildren(skeleton("lg", "w80", "w60", "", "w80", "lg", "w60"));
  $("report").setAttribute("aria-busy", "true");
  try {
    const report = await api(`/api/analyze/${encodeURIComponent(ticker)}`, { method: "POST" });
    state.reports[ticker] = report;
    if (state.selected === ticker) renderReport(report);
    setStatus("status", `Analysis finished at ${new Date().toLocaleTimeString()}.`);
    loadWatchlist();
    loadPortfolio();
  } catch (err) {
    setStatus("status", err.message, true);
    $("report").replaceChildren();
  } finally {
    button.disabled = false;
    $("report").removeAttribute("aria-busy");
  }
}

// ---- report --------------------------------------------------------------
function citeButton(report, docId, quote) {
  return el("button", { class: "cite", type: "button", text: docId, onclick: () => openDoc(report, docId, quote), "aria-label": `Show source ${docId}` });
}

function renderReport(r) {
  const f = r.forecast;
  const claimsById = Object.fromEntries([...r.claims, ...r.rebuttals].map((c) => [c.id, c]));
  const parts = [];

  parts.push(el("div", { class: "forecast" },
    el("div", { class: `prob ${f.probability >= 0.5 ? "up" : "down"}`, text: pct(f.probability) }),
    el("div", {},
      el("p", {}, el("strong", { text: f.statement })),
      el("p", { class: "small muted", text: `Starting point: historical base rate ${pct(f.base_rate)} (beat the index in ${r.price.base_rate_wins} of ${r.price.base_rate_windows} past 20-day windows, pulled toward 50%). Evidence moved it to ${pct(f.probability)}.` }),
      el("p", { class: "small muted", text: `Made ${f.made_on}. Resolves ${f.resolves_on}: check whether ${r.symbol} beat the NIFTY 50 by then.` }),
      r.previous_probability !== null ? el("p", { class: "small", text: `Previous run: ${pct(r.previous_probability)}. Now: ${pct(f.probability)}.` }) : null,
      r.reused ? el("p", { class: "small", text: `No evidence has changed since this analysis was made at ${new Date(r.generated_at).toLocaleTimeString()}, so it is shown again without new model calls.` }) : null,
    )));

  if (r.what_changed) parts.push(el("div", { class: "box", role: "note" }, el("h3", { text: "What changed since the last run" }), el("p", { text: r.what_changed })));

  const explainBox = el("div", { class: "box" });
  // lang marks the model's text so screen readers read Hindi with a Hindi voice.
  const renderExplain = (x, lang = explainBox.dataset.lang) => explainBox.replaceChildren(
    el("div", { class: "row between" }, el("h3", { text: "In plain language" }),
      el("div", { class: "lang" }, langButtons(), canSpeak ? listenButton(() => [x.summary, x.what_the_number_means, x.watch_out, x.disclosure].join(" "), lang) : null)),
    el("p", { text: x.summary, lang }),
    el("p", {}, el("strong", { text: "What the number means: " }), el("span", { lang, text: x.what_the_number_means })),
    el("p", {}, el("strong", { text: "Watch out: " }), el("span", { lang, text: x.watch_out })),
    el("p", { class: "small muted", text: x.disclosure }));
  const langButtons = () => el("div", { class: "lang", role: "group", "aria-label": "Explanation language" },
    ...[["en", "English"], ["hi", "हिन्दी"]].map(([code, label]) => el("button", {
      class: "btn small", type: "button", text: label, lang: code, "aria-pressed": String(explainBox.dataset.lang === code),
      onclick: async () => {
        if (canSpeak) speechSynthesis.cancel();
        explainBox.dataset.lang = code;
        if (!r.explanations[code]) {
          explainBox.replaceChildren(skeleton("w80", "w60", "w80"));
          try { r.explanations[code] = await api(`/api/explain/${encodeURIComponent(r.ticker)}?lang=${code}`); }
          catch (err) { explainBox.replaceChildren(el("p", { class: "status error", text: err.message })); return; }
        }
        renderExplain(r.explanations[code]);
      },
    })));
  explainBox.dataset.lang = "en";
  if (r.explanations.en) renderExplain(r.explanations.en);
  else explainBox.replaceChildren(el("div", { class: "row between" }, el("h3", { text: "In plain language" }), langButtons()),
    el("p", { class: "status error", text: "The plain-language summary could not be written this time. Choose a language to try again." }));
  parts.push(explainBox);

  parts.push(el("div", { class: "box" }, el("h3", { text: "Why this number" }),
    el("p", { class: "small muted", text: "The judge picks verified claims and weights them. The desk, not the model, turns them into a probability with capped steps." }),
    el("ul", { class: "factors" }, f.factors.map((x) => {
      const c = claimsById[x.claim_id] || {};
      return el("li", {},
        el("span", { class: `num ${tone(x.shift_pp)}`, text: `${signed(x.shift_pp, 1)} pts` }),
        el("span", {}, c.claim || x.claim_id, " ", citeButton(r, c.doc_id, c.match || c.quote), " ", badge(x.trust, "neutral"),
          el("span", { class: "small muted", text: ` ${x.why}` })));
    }))));

  parts.push(el("div", { class: "box" }, el("h3", { text: "Desk thesis" }), el("p", { text: r.thesis }),
    r.key_risks.length ? el("ul", {}, r.key_risks.map((k) => el("li", { text: k }))) : null));

  parts.push(el("h3", { text: `Debate: ${r.counts.verified} of ${r.counts.claims} claims verified against their sources` }));
  parts.push(el("div", { class: "debate" }, AGENTS.map(([agent, title]) => el("div", { class: "col" },
    el("h4", { text: title }),
    [...r.claims, ...r.rebuttals].filter((c) => c.agent === agent).map((c) => el("div", { class: `claim ${c.verified ? "" : "discarded"}` },
      c.target_claim_id ? el("span", { class: "small muted", text: `Rebuts ${c.target_claim_id}: ` }) : null,
      el("span", { text: `${c.id}. ${c.claim} ` }), c.verified ? citeButton(r, c.doc_id, c.match || c.quote) : null,
      c.verified ? null : el("span", { class: "why", text: `Discarded: ${c.reason}` })))))));

  const keptOut = r.evidence.filter((d) => d.verdict !== "accepted");
  parts.push(el("h3", { text: `Kept out of the analysis (${keptOut.length})` }));
  parts.push(keptOut.length ? el("ul", { class: "feed-list" }, keptOut.map(docItem)) : el("p", { class: "small muted", text: "Nothing was held or rejected." }));

  parts.push(el("details", { class: "box" }, el("summary", { text: `All evidence (${r.counts.documents} documents, ${r.counts.accepted} used)` }),
    dataTable("All evidence with trust and screening verdict", ["Id", "Title", "Source", "Trust", "Verdict"],
      r.evidence.map((d) => el("tr", {},
        el("td", {}, citeButton(r, d.id, "")), el("td", { text: d.title }), el("td", { class: "small", text: d.source_name }),
        el("td", {}, badge(d.trust, "neutral")), el("td", {}, badge(d.verdict)))))));

  const u = r.usage_totals;
  parts.push(el("details", { class: "box" }, el("summary", { text: "Run details: models, cost and warnings" }),
    el("p", { class: "small", text: `Models: ${Object.entries(r.models).map(([p, m]) => `${p} ${m}`).join(", ")}. ${u.calls} model calls, ${u.input_tokens.toLocaleString()} input and ${u.output_tokens.toLocaleString()} output tokens, ${u.fallbacks} provider fallbacks.` }),
    el("ul", { class: "small" }, r.usage.map((x) => el("li", { text: `${x.role}: ${x.provider} ${x.model}, ${x.input_tokens}+${x.output_tokens} tokens, ${x.seconds}s${x.skipped && x.skipped.length ? ` (after ${x.skipped.join(", ")})` : ""}` }))),
    r.guardrail_removed.length ? el("p", { class: "small", text: `Guardrails removed ${r.guardrail_removed.length} sentence(s) with promissory language.` }) : null,
    r.warnings.length ? el("ul", { class: "small" }, r.warnings.map((w) => el("li", { class: "down", text: w }))) : null));

  parts.push(el("p", { class: "small muted", text: r.disclosure }));
  $("report").replaceChildren(...parts);
}

function docItem(d) {
  return el("li", {},
    el("div", { class: "row between" }, el("strong", { text: `${d.id}: ${d.title}` }), badge(d.verdict)),
    el("div", { class: "small muted", text: `${d.source_name}${d.url ? ` · ${d.url}` : ""} · trust: ${d.trust}` }),
    el("ul", { class: "small" }, d.flags.map((x) => el("li", { text: x }))));
}

// Match a quote despite typographic hyphens/quotes, spacing and thousands separators.
function findQuote(text, quote) {
  const q = (quote || "").trim().replace(/[.\s]+$/, "");
  if (!q) return null;
  const pattern = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    .replace(/[-‐-—−]/g, "[-‐-—−]")
    .replace(/['‘’]/g, "['‘’]")
    .replace(/["“”]/g, '["“”]')
    .replace(/(\d)(?=\d)/g, "$1,?")
    .replace(/\s+/g, "\\s+");
  const m = new RegExp(pattern, "i").exec(text);
  return m ? [m.index, m.index + m[0].length] : null;
}

function openDoc(report, docId, quote) {
  const d = report.evidence.find((x) => x.id === docId);
  if (!d) return;
  $("doc-title").textContent = `${d.id}: ${d.title}`;
  $("doc-meta").textContent = `${d.source_name} · ${d.published_at || "undated"} · trust: ${d.trust} · verdict: ${d.verdict}`;
  const text = $("doc-text");
  const span = findQuote(d.text, quote);
  if (span) text.replaceChildren(d.text.slice(0, span[0]), el("mark", { text: d.text.slice(...span) }), d.text.slice(span[1]));
  else text.textContent = d.text;
  const link = $("doc-link");
  link.hidden = !d.url;
  if (d.url) link.href = d.url;
  $("doc-dialog").showModal();
}

// ---- feed ------------------------------------------------------------------
async function loadFeed() {
  try {
    const items = await api("/api/feed");
    $("feed-list").replaceChildren(...(items.length ? items.slice().reverse().map(docItem) : [el("li", { class: "muted", text: "No items yet." })]));
  } catch (err) {
    $("feed-list").replaceChildren(el("li", { class: "status error", text: err.message }));
  }
}

async function submitFeed(event) {
  event.preventDefault();
  const form = event.target;
  if (!form.reportValidity()) return;
  const data = Object.fromEntries(new FormData(form).entries());
  setStatus("feed-status", "Screening the item...");
  try {
    const doc = await api("/api/feed", { method: "POST", body: JSON.stringify(data) });
    setStatus("feed-status", `${doc.id}: ${doc.flags[doc.flags.length - 1] || doc.verdict}`, doc.verdict === "rejected");
    form.reset();
    loadFeed();
  } catch (err) {
    setStatus("feed-status", err.message, true);
  }
}

// ---- portfolio ---------------------------------------------------------------
async function loadPortfolio() {
  const box = $("portfolio");
  box.replaceChildren(skeleton("w80", "lg", "w60"));
  box.setAttribute("aria-busy", "true");
  let p;
  try { p = await api("/api/portfolio"); } catch (err) { box.replaceChildren(el("p", { class: "status error", text: err.message })); return; }
  finally { box.removeAttribute("aria-busy"); }
  box.replaceChildren(...[
    el("div", { class: "kv" },
      ...[["Invested", inr(p.invested_inr)], ["Cash", inr(p.cash_inr)], [`1-day VaR (${pct(p.var_confidence)})`, `${p.var_1d_pct}%`],
        ["4-week VaR (approx.)", `${p.var_20d_pct}%`]].map(([k, v]) => el("div", {}, el("span", { class: "k", text: k }), el("span", { class: "v", text: v })))),
    p.scaled_for_drawdown ? el("p", { class: "small", text: "Positions were scaled down to keep the backtested drawdown inside the limit." }) : null,
    el("h3", { text: "Holdings" }),
    p.holdings.length ? dataTable("Paper portfolio holdings", ["Stock", "Sector", "Beat odds", "Basis", "Weight", "Shares", "Value"], p.holdings.map((h) => el("tr", {},
      el("td", { text: h.symbol }), el("td", { text: h.sector }), el("td", { class: "num", text: pct(h.probability) }),
      el("td", { class: "small", text: h.basis }), el("td", { class: "num", text: pct(h.weight, 1) }),
      el("td", { class: "num", text: String(h.shares) }), el("td", { class: "num", text: inr(h.value_inr) }))))
      : el("p", { class: "small muted", text: "No stock has an edge above a coin flip right now, so the paper portfolio stays in cash." }),
    el("h3", { text: "Risk limits" }),
    dataTable("Risk limits, allowed versus actual", ["Limit", "Allowed", "Actual", "Status"], p.limits.map((l) => el("tr", {},
      el("td", { text: l.limit }), el("td", { class: "num", text: pct(l.max ?? l.min, 0) + (l.min !== undefined ? " min" : " max") }),
      el("td", { class: "num", text: pct(l.actual, 1) }), el("td", {}, badge(l.ok ? "within" : "breach", l.ok ? "accepted" : "rejected"))))),
    el("h3", { text: "Stress tests (illustrative scenarios)" }),
    dataTable("Stress tests: portfolio move and paper profit or loss", ["Scenario", "Portfolio move", "Paper P&L"], p.stress_tests.map((s) => el("tr", {},
      el("td", { text: s.scenario }), el("td", { class: `num ${tone(s.pnl_pct)}`, text: `${signed(s.pnl_pct)}%` }),
      el("td", { class: `num ${tone(s.pnl_inr)}`, text: inr(s.pnl_inr) })))),
  ].filter(Boolean));
}

async function loadAbout() {
  try {
    const a = await api("/api/about");
    const models = Object.entries(a.models).map(([p, m]) => `${p}: ${m}`).join(", ");
    $("about-line").textContent = `Market data: ${a.data_source} (NSE daily closes, company profiles, news). Models: ${models || "none configured"}.`;
  } catch (err) {
    $("about-line").textContent = `Could not load model details: ${err.message}`;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  $("run").addEventListener("click", runAnalysis);
  $("feed-form").addEventListener("submit", submitFeed);
  $("pf-refresh").addEventListener("click", loadPortfolio);
  $("doc-close").addEventListener("click", () => $("doc-dialog").close());
  loadWatchlist();
  loadFeed();
  loadPortfolio();
  loadAbout();
});
