// Entry point: wire the page's controls and load every panel.

import { runAnalysis, select } from "./analysis.js";
import { api } from "./api.js";
import { $ } from "./dom.js";
import { fillTickerOptions, initFeedForm, loadFeed } from "./feed.js";
import { loadPortfolio } from "./portfolio.js";
import { initSourceDialog } from "./sources.js";
import { state } from "./state.js";
import { loadWatchlist } from "./watchlist.js";

async function loadAbout() {
  try {
    const a = await api("/api/about");
    state.languages = a.languages;
    const models = Object.entries(a.models)
      .map(([provider, chain]) => `${provider}: ${chain}`)
      .join(", ");
    $("about-line").textContent =
      `Market data: ${a.data_source} (NSE daily closes, company profiles, news). ` +
      `Models: ${models || "none configured"}.`;
  } catch (err) {
    $("about-line").textContent = `Could not load model details: ${err.message}`;
  }
}

$("run").addEventListener("click", runAnalysis);
$("pf-refresh").addEventListener("click", loadPortfolio);
initFeedForm();
initSourceDialog();
loadAbout();
loadWatchlist(select).then(() => fillTickerOptions(state.watch));
loadFeed();
loadPortfolio();
