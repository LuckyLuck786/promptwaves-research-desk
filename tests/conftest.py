"""Offline fakes: a deterministic market and a scripted LLM that records every prompt."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd
import pytest

from desk.config import BENCHMARK_TICKER
from desk.market.universe import WATCHLIST
from desk.research.llm import Usage

DAYS = 600
DOC = re.compile(r'<doc id="(?P<id>[^"]+)"[^>]*>\n(?P<text>.*?)\n</doc>', re.DOTALL)
CLAIM_ID = re.compile(r"^(C\d+) \(", re.MULTILINE)
WRITE_IN = re.compile(r"^Write in (\w+)", re.MULTILINE)
# One plain sentence per language, so the desk's check that a reply is in the right script passes.
IN_LANGUAGE = {
    "English": "Simple summary.",
    "Hindi": "सरल सारांश।",
    "Bengali": "সহজ সারাংশ।",
    "Marathi": "सोपा सारांश.",
    "Tamil": "எளிய சுருக்கம்.",
    "Telugu": "సులభమైన సారాంశం.",
}


class FakeMarket:
    def __init__(self, seed: int = 7) -> None:
        rng = np.random.default_rng(seed)
        dates = pd.bdate_range(end="2026-12-09", periods=DAYS)
        cols = {}
        for n, t in enumerate([s.ticker for s in WATCHLIST] + [BENCHMARK_TICKER]):
            drift = 0.0004 + 0.0001 * (n % 4)
            cols[t] = 100 * np.exp(np.cumsum(rng.normal(drift, 0.012, DAYS)))
        self._closes = pd.DataFrame(cols, index=dates)

    def closes(self) -> pd.DataFrame:
        return self._closes

    def profile(self, ticker: str) -> dict:
        return {
            "industry": "Banks - Regional",
            "sector": "Financial Services",
            "marketCap": 1.2e13,
            "trailingPE": 18.9,
            "returnOnEquity": 0.142,
            "revenueGrowth": 0.08,
        }

    def quarterly_income(self, ticker: str) -> pd.DataFrame:
        cols = [pd.Timestamp("2025-06-30"), pd.Timestamp("2025-03-31")]
        return pd.DataFrame(
            {cols[0]: [5.0e11, 1.6e11], cols[1]: [4.8e11, 1.7e11]}, index=["Total Revenue", "Net Income"]
        )

    def news(self, ticker: str) -> list[dict]:
        return [
            {
                "content": {
                    "title": "Bank lifts loan growth outlook after strong quarter",
                    "summary": "Management said deposits grew 15% from a year earlier.",
                    "pubDate": "2026-12-08T10:00:00Z",
                    "provider": {"displayName": "Reuters"},
                    "canonicalUrl": {"url": "https://www.reuters.com/markets/asia/bank-loan-growth"},
                }
            }
        ]


def _first_sentence(text: str) -> str:
    return text.split(". ")[0]


class FakeLLM:
    """Bull/bear/skeptic each cite the price document; the bear also invents one claim."""

    judge_model = None

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.english_replies_left = 0

    def describe(self) -> dict:
        return {"groq": "fake-groq", "gemini": "fake-gemini"}

    async def json(self, role: str, prefer: str, system: str, user: str, lead_model: str | None = None):
        self.prompts.append(system + "\n" + user)
        docs = {m["id"]: m["text"] for m in DOC.finditer(user)}
        px = next((i for i in docs if i.startswith("PX-")), None)
        usage = Usage(role, prefer, "fake", 100, 50, 0.01)
        if role in ("bull", "bear", "skeptic"):
            claims = [
                {
                    "claim": f"{role} view based on recent prices.",
                    "doc_id": px,
                    "quote": _first_sentence(docs[px]),
                    "strength": 2,
                }
            ]
            if role == "bear":
                claims.append(
                    {
                        "claim": "Profit fell 42% last quarter.",
                        "doc_id": px,
                        "quote": "net profit fell 42% in the quarter",
                        "strength": 3,
                    }
                )
            return {"claims": claims}, usage
        if role.endswith("rebuttal"):
            target = CLAIM_ID.search(user)
            return {
                "rebuttals": [
                    {
                        "target_claim_id": target.group(1) if target else "C1",
                        "claim": "Prices say otherwise.",
                        "doc_id": px,
                        "quote": _first_sentence(docs[px]),
                        "strength": 1,
                    }
                ]
            }, usage
        if role == "judge":
            ids = CLAIM_ID.findall(user)
            return {
                "thesis": "Mixed evidence. This stock is a guaranteed winner.",
                "factors": [
                    {"claim_id": ids[0], "direction": "up", "weight": 2, "why": "momentum"},
                    {"claim_id": "C99", "direction": "up", "weight": 3, "why": "invented"},
                ],
                "key_risks": ["Rates may rise."],
                "what_changed": "A new item arrived.",
            }, usage
        language = WRITE_IN.search(user).group(1)
        if self.english_replies_left:  # imitate a model that ignores the language it was asked for
            self.english_replies_left -= 1
            language = "English"
        sentence = IN_LANGUAGE[language]
        return {"summary": sentence, "what_the_number_means": sentence, "watch_out": sentence}, usage


@pytest.fixture
def market() -> FakeMarket:
    return FakeMarket()


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()
