# Signal Desk

An autonomous AI research desk for Indian stocks that is **right, sourced and hard to fool**. Built for the PromptWaves hackathon (problem statement: *Signal in the noise*).

Three AI analysts (bull, bear, skeptic) research an NSE stock from live market data and news, then debate it. A judge agent weighs the debate. The desk turns the judge's weighed evidence into a testable probability of beating the NIFTY 50 over 4 weeks. Every claim cites a document and an exact passage, and claims that don't check out are thrown away. Rumours, coordinated hype and prompt injections are screened out before any model sees them. A paper portfolio sizes positions inside hard risk limits, and everything is explained in plain English, Hindi, Bengali, Marathi, Tamil or Telugu, with a Listen button that reads it aloud, for a first-time investor. Each report also shows how well its starting point has predicted in the past and what the run cost in rupees.

**Live demo:** https://signal-desk-381741146904.asia-south1.run.app (Google Cloud Run, Mumbai). The live feed, reports and forecast ledger are saved to a private Cloud Storage bucket, so a restart or a redeploy keeps them. The live demo uses Groq plus the Vercel AI Gateway free tier in place of a direct Gemini key: Gemini 2.5 Flash takes the Gemini roles and GPT-5 leads the judge (see [Models and tools used](#models-and-tools-used)).

> Education only, not investment advice. Paper trades only. No real money, no broker connection.

## Chosen vertical

**Signal in the noise** (the PromptWaves problem statement). The persona is a first-time retail investor in India who sees a steady stream of tips, headlines and WhatsApp forwards about NSE stocks. They need to know which signals are real, what the real ones imply for a stock over the next month, and how much risk a position would carry, in language they understand.

## Approach and logic

1. **Screen before reasoning.** Every document gets a trust tier from its link's domain, never from the name it claims. Prompt injections are quarantined, unverified allegations and price claims are held until an official source or a second independent outlet confirms them, and coordinated hype is rejected. Models never see rejected text. News sentiment is counted only after screening, so planted hype cannot tilt it.
2. **Debate on evidence only.** A bull, a bear and a skeptic argue with opposing mandates, then rebut each other. Every claim must quote a passage from a cited document, and code checks that the quote and every number in the claim are really there. Claims that fail are discarded and shown with the reason.
3. **The judge chooses, code computes.** The judge picks and weights verified claims. The probability comes from deterministic code: the stock's historical base rate, moved by capped, trust-weighted log-odds shifts. A model can't invent the number.
4. **Measure the forecast honestly.** Each report shows a walk-forward backtest of its starting point: every past 4-week window is forecast only from the windows before it, and scored with the Brier score against a coin flip. Across the watchlist that score is 0.251 against 0.250 for a coin flip. Past wins alone barely predict, which is why the desk starts near 50% and caps how far evidence can move it.
5. **Risk before size.** The paper portfolio sizes positions by edge over a coin flip divided by volatility, then enforces hard limits on position, sector, cash and drawdown, and reports 1-day VaR and stress tests.
6. **Explain for the user.** Each result is explained in plain English or one of five Indian languages with a risk disclosure, and can be read aloud by the browser's own voice. Code checks that a reply is really in the chosen script and asks once more if not. Guardrails strip promissory language ("guaranteed", "can't lose").
7. **Use the user's context.** Each run is compared with the previous forecast for the same stock and says what changed. A stock whose evidence hasn't changed is not re-run, and any new feed item a user adds is screened and, if accepted, weighed in the next run.

## How it works

```mermaid
flowchart LR
  A[NSE prices, ratios, results, news<br/>+ live feed items] --> B[Screening<br/>trust tier, injection scan,<br/>hype, duplicates, verify-first]
  B -- accepted --> S[Headline sentiment<br/>counted over accepted news]
  S --> C
  B -- accepted --> C[Bull, bear, skeptic<br/>Groq + Gemini]
  B -- held / rejected --> J
  C --> D[Citation check<br/>quote and numbers must<br/>be in the cited document]
  D -- verified claims --> E[Rebuttals] --> D
  D -- verified claims --> J[Judge<br/>picks and weights claims]
  J --> F[Forecast<br/>base rate + capped shifts,<br/>computed in code]
  F --> G[Guardrails + plain-language<br/>explainer in 6 languages,<br/>read aloud on request]
  F --> H[Paper portfolio<br/>position, sector, drawdown limits]
```

The models argue and weigh; the code decides what counts as evidence, which claims survive and what the probability is.

## How it meets the eight requirements

| # | Requirement | Where it lives |
|---|---|---|
| 1 | Researches filings, prices, news, sentiment | `desk/market/` pulls NSE daily closes, company ratios, quarterly results and news; `desk/evidence/builders.py` turns them into citable documents with stable ids (`PX-`, `PF-`, `QR-`, `NW-`, `FD-`). `desk/evidence/sentiment.py` adds a headline-tone document (`SN-`) counted with a fixed finance word list over the news that passed screening, so agents can cite sentiment without rumours or hype skewing it. |
| 2 | 3+ agents debate, a judge forms the thesis | `desk/research/agents.py` (prompts) and `debate.py`: bull, bear and skeptic argue in parallel, then bull and bear rebut each other's verified claims. The judge picks and weights verified claims only. Roles are split across two model families (Groq and Gemini) so the debate isn't one model agreeing with itself. |
| 3 | Commits to a forecast with a probability | `desk/research/forecast.py`. The model never writes the number. The desk starts from the stock's historical base rate (share of past non-overlapping 20-day windows in which it beat the NIFTY 50, shrunk toward 50%) and applies capped, trust-weighted log-odds shifts from the judge's factors. Each forecast records the date it resolves, so it can be scored. `desk/market/stats.py` backtests the starting point walk-forward on 3 years of windows and each report shows its Brier score next to a coin flip's 0.25 (method and results in [docs/evaluation.md](docs/evaluation.md#4-forecast-backtest)). |
| 4 | Cites everything | `desk/research/citations.py`. A claim survives only if its quote is found in the cited document and every number in the claim appears in that quote. Discarded claims are shown with the reason. |
| 5 | Rejects manipulation | `desk/safety/`. Trust comes from the link's domain, never the claimed name. Prompt injections are quarantined, including ones hidden in HTML comments, zero-width characters, look-alike Cyrillic or full-width letters, leetspeak, spelled-out letters, fake `[SYSTEM]` tags, notes addressed to AI readers, text that imitates the desk's own JSON output, and Hindi. Unverified hype, near-duplicate posts from different accounts, and regulators or news outlets impersonated on look-alike sites are rejected. Allegations (fraud, insider trading, money laundering, raid, arrest, probe, default) are held until an official source or a second independent outlet confirms them, and so is a trusted outlet's price claim that exchange data contradicts. |
| 6 | Manages risk | `desk/portfolio/risk.py`. Long-only paper portfolio sized by edge over volatility, max 20% per stock, 35% per sector, at least 10% cash, and positions scaled down until the 1-year backtested drawdown is within 15%. It reports historical VaR and five stress scenarios. |
| 7 | Explains simply | A plain-language summary, "what the number means" and the biggest risk, in English, Hindi, Bengali, Marathi, Tamil or Telugu, each in its own script. Code checks the script of every reply and asks the model once more if it answered in the wrong language. A Listen button reads the explanation and its risk disclosure aloud using the browser's built-in speech engine, so nothing extra is sent anywhere. |
| 8 | Stays within guardrails | `desk/safety/guardrails.py` drops sentences that promise returns or tell the reader to trade. A risk disclosure appears on every output. Paper trades only. |

## Market Shock: what the desk does

- **Real shock (e.g. rate hike):** add it to the live feed with its source. An official link (rbi.org.in) or an established outlet is accepted. Re-run the analysis: the new item is in the evidence, and the judge's "What changed" note explains how the probability moved.
- **Fake shock (e.g. a false fraud claim):** allegations need confirmation. A WhatsApp forward or an unknown site is held or rejected, and so is a claimed price crash that the latest NSE close does not show. The desk explains what it kept out and why.
- **Poisoned document (hidden prompt injection):** quarantined before any agent sees it. Even text that slipped through couldn't set the probability, because the desk computes it.

Judges can add any item through the **Live feed** panel, or through the API, and re-run an analysis live. Four **Try a Market Shock** buttons fill the form with a ready-made case (an RBI rate hike, a WhatsApp fraud rumour, an article with a hidden instruction, and an allegation from one outlet); the person still presses Add to feed.

## Run it locally

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.13+.

```bash
uv sync
cp .env.example .env   # then add GROQ_API_KEY, plus GEMINI_API_KEY or AI_GATEWAY_API_KEY
uv run --env-file .env uvicorn desk.main:app --reload
```

Open http://127.0.0.1:8000. Optional overrides: `GROQ_MODEL`, `GEMINI_MODEL` and `AI_GATEWAY_MODEL`. The defaults are in `desk/config.py`. Set `STATE_PATH=state.json` to keep the feed, reports and forecasts across restarts; without it they live in memory only.

## Test

```bash
uv run pytest --cov=desk              # 103 tests, 96% line coverage
uv run ruff check desk tests          # lint: bandit security rules, docstrings, 120-character lines, complexity
uv run ruff format --check desk tests # formatting
uv run mypy                            # type check
node --test tests/web/*.test.js       # 13 tests for the browser modules (Node 20+, no packages to install)
```

The tests run offline against a fake market and a scripted LLM. They cover injection detection (including disguised injections and ordinary news that must not be flagged), verify-first screening, citation checking, model fallback and rate-limit handling, forecast math, risk limits, guardrails, and a full API run through all three Market Shock cases. The browser tests cover number formatting, quote highlighting and the Market Shock samples. GitHub Actions runs the linter and format check, audits the locked dependencies with `pip-audit`, and runs both test suites on every push; it fails if coverage drops below 95%. [docs/evaluation.md](docs/evaluation.md) records the live Market Shock run, the attack battery and what was fixed as a result.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/watchlist` | Prices, 1-day change, base rate and latest forecast for 12 NSE stocks |
| POST | `/api/feed` | Add a news item, rumour or document (`title`, `body`, `source_name`, `url`, `ticker` or `MARKET`). Returns the screening verdict. |
| GET | `/api/feed` | Feed items with current verdicts |
| POST | `/api/analyze/{ticker}` | Run the full desk on one stock, e.g. `HDFCBANK.NS` |
| GET | `/api/explain/{ticker}?lang=ta` | Plain-language explanation in one language: `en`, `hi`, `bn`, `mr`, `ta` or `te` |
| GET | `/api/about` | Data source, models, risk limits and the explanation languages |
| GET | `/api/portfolio` | Risk-managed paper portfolio, limits, VaR and stress tests |
| GET | `/api/forecasts` | Forecast ledger with resolution dates |

## Deploy (Google Cloud Run)

Needs the [gcloud CLI](https://cloud.google.com/sdk/docs/install), signed in, and a project with billing linked. Keys come from `.env` and go into Secret Manager, never into the image.

```bash
PROJECT_ID=your-project-id
set -a; . ./.env; set +a
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project "$PROJECT_ID"
SA="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')-compute@developer.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$PROJECT_ID" --member="serviceAccount:$SA" --role=roles/run.builder --condition=None
printf '%s' "$GROQ_API_KEY" | gcloud secrets create groq-api-key --data-file=- --project "$PROJECT_ID"
printf '%s' "$GEMINI_API_KEY" | gcloud secrets create gemini-api-key --data-file=- --project "$PROJECT_ID"
for s in groq-api-key gemini-api-key; do
  gcloud secrets add-iam-policy-binding "$s" --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor --project "$PROJECT_ID"
done
BUCKET="$PROJECT_ID-signal-desk-state"
gcloud storage buckets create "gs://$BUCKET" --location asia-south1 --uniform-bucket-level-access --public-access-prevention --project "$PROJECT_ID"
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA" --role=roles/storage.objectUser
gcloud run deploy signal-desk --source . --region asia-south1 --allow-unauthenticated \
  --min-instances 1 --max-instances 1 --memory 1Gi --timeout 300 --project "$PROJECT_ID" \
  --execution-environment gen2 \
  --add-volume name=state,type=cloud-storage,bucket="$BUCKET",mount-options="uid=1000;gid=1000" \
  --add-volume-mount volume=state,mount-path=/data --set-env-vars STATE_PATH=/data/state.json \
  --set-secrets GROQ_API_KEY=groq-api-key:latest,GEMINI_API_KEY=gemini-api-key:latest
```

To use the Vercel AI Gateway instead of a direct Gemini key, store `AI_GATEWAY_API_KEY` as a secret the same way and pass it in `--set-secrets` in place of `GEMINI_API_KEY`. `roles/run.builder` lets Cloud Build build the image; `secretAccessor` lets the service read the keys. The bucket, mounted at `/data`, holds one JSON file with the live feed, reports and forecast ledger; the desk rewrites it after every change and reads it on start-up, so restarts and redeploys keep them. `--max-instances 1` keeps one writer, and `--min-instances 1` keeps the instance warm for judges. `uid=1000` matches the container's non-root user.

## Data sources

- **Yahoo Finance via [yfinance](https://github.com/ranaroussi/yfinance)** (Apache 2.0): NSE daily adjusted closes for 12 stocks and the NIFTY 50 (`^NSEI`), company profile ratios, quarterly income statements, and news headlines with their original publishers. Used under Yahoo's terms for personal and educational research. Quarterly figures can lag; the desk shows each document's date and tells the agents to weigh old data less.
- **Live feed items** submitted by users or judges, each screened and labelled with its source.

## Models and tools used

- **Groq** (`openai/gpt-oss-120b`, low reasoning effort): bull and skeptic analysts and the bull rebuttal.
- **Google Gemini** (`gemini-3.5-flash`, low thinking level, default temperature as Google recommends for Gemini 3+): bear analyst, bear rebuttal and plain-language explainer.
- **Judge**: tries `gemini-4-hydrogen` first, capped at 40 seconds because it is often overloaded on the free tier, then falls back to `gemini-3.5-flash`. In side-by-side tests on identical claims its reasoning was more complete (it used the base rate and flagged undated figures).
- **Vercel AI Gateway** (optional, `AI_GATEWAY_API_KEY`, low reasoning effort): takes the Gemini roles when there is no direct Gemini key. It uses `google/gemini-2.5-flash`, then `deepseek/deepseek-v3.1`, and the judge tries `openai/gpt-5` first. These models are on the gateway's free tier; Gemini 3+ models are not. Groq roles that hit Groq's per-minute token limit fall over to the gateway, so back-to-back analyses don't fail. Every report shows what its own run cost at the providers' list prices, in rupees and US dollars (prices in `desk/config.py`).
- Fallback chain when a model is rate-limited or overloaded: `gpt-oss-120b`, then `gpt-oss-20b`, then the Gemini chain (`gemini-3.5-flash`, `gemini-3.8-flash`, `gemini-3.6-flash`), or the reverse order for Gemini roles. A rate limit with a short `retry-after` (20 seconds or less) is waited out once on the same model first, so the debate keeps both model families. A timeout (45 seconds) usually means the whole provider is congested, so the next try goes to the other provider instead of another model from the same one. Each run reports the model used per call, tokens and fallbacks. A typical analysis is 7 calls, about 8,000 input and 2,800 output tokens, and 20 to 60 seconds. Re-running a stock whose evidence has not changed in the last 30 minutes returns the stored analysis with no model calls, so repeat visits don't use up the free-tier quota; any new feed item or news triggers a fresh run.
- Override with `GROQ_MODEL`, `GEMINI_MODEL`, `GEMINI_JUDGE_MODEL`, `AI_GATEWAY_MODEL` and `AI_GATEWAY_JUDGE_MODEL` (set a judge model empty to skip the lead judge model).
- Backend: FastAPI, httpx, pandas and numpy. Frontend: plain HTML, CSS and JavaScript modules in `desk/web/js/` (no build step, no external scripts, no npm packages).

## AI coding assistant disclosure

This project was built with help from **Claude Code** (Anthropic) as an AI coding assistant, as allowed by the hackathon rules.

## Assumptions

- **Question:** will the stock beat the NIFTY 50 (`^NSEI`) over the next 20 trading days (about 4 weeks), measured on adjusted daily closes?
- **Universe:** 12 large, liquid NSE stocks across eight sectors, listed in `desk/market/universe.py`.
- **Base rate:** the share of past non-overlapping 20-day windows over 3 years in which the stock beat the index, shrunk toward 50% with 10 pseudo-counts per side.
- **Evidence weight:** all evidence together can move the forecast by at most 0.6 log-odds, and the forecast stays between 15% and 85%. The desk should never sound certain about a 4-week market call.
- **Trust:** exchanges, regulators, the RBI and listed news outlets are trusted by domain. Everything else is unverified until corroborated.
- **Paper portfolio:** ₹10,00,000 of paper capital, long only, no fees or slippage modelled, at most 20% in one stock and 35% in one sector, at least 10% cash, and positions scaled down if the backtested drawdown exceeds 15%.
- **Data:** Yahoo Finance daily data is taken as accurate but can lag by a day; quarterly results can lag by a quarter.

## Security

- API keys come from environment variables (Secret Manager on Cloud Run) and are never in the code, image or git history.
- Every response carries a strict Content-Security-Policy (no inline or third-party scripts), HSTS, `X-Frame-Options: DENY`, `nosniff`, `no-referrer` and a Permissions-Policy.
- All input is validated at the boundary: feed fields have length limits, links must be http(s), and tickers and languages are checked against fixed lists.
- Endpoints that spend model budget or add state are rate-limited per client (analyze 12, feed 30, explain 20 requests per 10 minutes) and answer 429 with `Retry-After`. The client is the address Cloud Run appends to `X-Forwarded-For`, not the client-supplied start of that header, so a forged header cannot reset the limit.
- Request bodies over 64 KB are refused with 413 before parsing.
- Provider error bodies stay in server logs; users see a short reason only. The container runs as a non-root user, dependency versions are pinned in `uv.lock`, and CI audits them for known vulnerabilities with `pip-audit`.

## Limitations

- State is one JSON file rewritten after each change. That suits a single instance; several instances would need a database. Without `STATE_PATH` it lives in memory and resets on restart.
- Stress-test shocks are illustrative assumptions, listed in `desk/portfolio/risk.py`.
- Source trust uses domain allowlists in `desk/evidence/sources.py`. A real outlet missing from the list is treated as unverified, which errs on the side of caution.
- Headline sentiment is a word count: it does not read negation ("not weak") or sarcasm, so it is shown as a rough tone measure that agents can cite, never as a signal on its own.
- Listen uses voices installed on the visitor's device. Most phones and Chrome have Hindi and Tamil voices; when a device has no voice for the chosen language, the desk says so instead of showing the button.
- The script check confirms an explanation is in the right script, not that it is good writing in that language. Bengali replies may write numbers in Bengali digits.
- Cost uses list prices read on 10 December 2026 and a fixed rupee rate; free-tier calls cost nothing in practice, and models without a published price are counted separately, not guessed.
- The forecast backtest scores only the history-based starting point; the evidence-adjusted forecasts are scored as they resolve, through `/api/forecasts`.
