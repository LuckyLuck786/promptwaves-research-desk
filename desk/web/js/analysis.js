// The analysis panel: choosing a stock, running the debate and showing its report.

import { api } from "./api.js";
import { $, el, setStatus, skeleton } from "./dom.js";
import { signed } from "./format.js";
import { loadPortfolio } from "./portfolio.js";
import { renderReport } from "./report.js";
import { state } from "./state.js";
import { stopSpeaking } from "./voice.js";
import { loadWatchlist, markSelected } from "./watchlist.js";

const NO_REPORT = "No analysis yet. Run one to see the debate, the forecast and every source.";

const showReport = (report) => $("report").replaceChildren(...renderReport(report));

export async function select(ticker) {
  state.selected = ticker;
  const s = state.watch.find((w) => w.ticker === ticker);
  $("analysis-h").textContent = `${s.name} (${s.symbol})`;
  $("analysis-sub").textContent =
    `${s.sector} · last close Rs ${s.last_close.toLocaleString("en-IN")} on ${s.last_date} · ` +
    `20-day ${signed(s.return_20d_pct)}% vs NIFTY 50 ${signed(s.index_20d_pct)}%`;
  $("run").disabled = false;
  markSelected(ticker);
  stopSpeaking();
  setStatus("status", "");
  if (!state.reports[ticker]) {
    try {
      state.reports[ticker] = await api(`/api/report/${encodeURIComponent(ticker)}`);
    } catch (err) {
      if (!err.message.startsWith("No analysis yet")) setStatus("status", err.message, true);
    }
  }
  if (state.reports[ticker]) showReport(state.reports[ticker]);
  else $("report").replaceChildren(el("p", { class: "muted", text: NO_REPORT }));
  $("analysis").focus();
}

export async function runAnalysis() {
  const ticker = state.selected;
  const button = $("run");
  const report = $("report");
  button.disabled = true;
  setStatus(
    "status",
    "Researching: three agents are debating the evidence and a judge is weighing them. " +
      "This takes about 30 to 60 seconds.",
  );
  report.replaceChildren(skeleton("lg", "w80", "w60", "", "w80", "lg", "w60"));
  report.setAttribute("aria-busy", "true");
  try {
    state.reports[ticker] = await api(`/api/analyze/${encodeURIComponent(ticker)}`, { method: "POST" });
    if (state.selected === ticker) showReport(state.reports[ticker]);
    setStatus("status", `Analysis finished at ${new Date().toLocaleTimeString()}.`);
    loadWatchlist(select);
    loadPortfolio();
  } catch (err) {
    setStatus("status", err.message, true);
    report.replaceChildren();
  } finally {
    button.disabled = false;
    report.removeAttribute("aria-busy");
  }
}
