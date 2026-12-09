import asyncio
from datetime import date

from desk.evidence.models import Document, Trust, Verdict
from desk.evidence.sentiment import headline_tone, sentiment_document
from desk.market.universe import WATCHLIST
from desk.research.citations import Claim, verify
from desk.research.pipeline import Desk

STOCK = WATCHLIST[0]


def news(doc_id: str, title: str, ticker: str = STOCK.ticker, kind: str = "news") -> Document:
    return Document(
        id=doc_id,
        ticker=ticker,
        title=title,
        text=title,
        source_name="Reuters",
        url=None,
        published_at=None,
        kind=kind,
        trust=Trust.MEDIA,
    )


def test_headline_tone_counts_clear_finance_words():
    assert headline_tone("Shares surge after profit beats estimates") == 1
    assert headline_tone("Stock falls as regulator opens probe") == -1
    assert headline_tone("Board meets on Friday") == 0
    assert headline_tone("Revenue rises but margins decline") == 0


def test_sentiment_document_counts_only_this_stock_and_is_citable():
    docs = [
        news("NW-1", "Shares surge on strong orders"),
        news("NW-2", "Stock slides after downgrade"),
        news("NW-3", "Annual meeting on Friday"),
        news("NW-4", "Rival soars", ticker="OTHER.NS"),
        news("PX-1", "Prices rally", kind="price_stats"),
    ]
    doc = sentiment_document(STOCK, docs, today=date(2026, 12, 10))
    assert doc.id == f"SN-{STOCK.symbol}"
    assert doc.trust == Trust.MEDIA
    assert doc.verdict == Verdict.ACCEPTED
    assert "1 of 3 screened headlines" in doc.text
    assert "NW-4" not in doc.text
    assert "PX-1" not in doc.text
    assert "Net headline tone is +0.00" in doc.text
    checked = verify(
        Claim(
            id="C1",
            agent="bull",
            claim="Headline tone is balanced at +0.00.",
            doc_id=doc.id,
            quote="Net headline tone is +0.00 on a scale from -1 (all negative) to +1 (all positive)",
            strength=1,
            stance="bull",
        ),
        {doc.id: doc},
    )
    assert checked.verified


def test_no_headlines_means_no_sentiment_document():
    assert sentiment_document(STOCK, []) is None


def test_rejected_hype_does_not_sway_the_tone(market, llm):
    desk = Desk(market, llm)
    asyncio.run(
        desk.add_feed_item(
            "Shares will soar 300%, rally guaranteed, buy now before it explodes",
            "Everyone is buying. Rally rally rally.",
            "PumpGroup Telegram",
            None,
            STOCK.ticker,
        )
    )
    report = asyncio.run(desk.analyze(STOCK.ticker))
    tone = next(d for d in report["evidence"] if d["kind"] == "sentiment")
    assert "1 of 1 screened headlines" in tone["text"]  # only the accepted Reuters story counts
    assert any(f'id="{tone["id"]}"' in p for p in llm.prompts)  # the agents can cite it
