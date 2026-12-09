"""Live state saved as one JSON file, so a restart or a redeploy keeps the feed, reports and forecasts."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from desk.evidence.models import Document

SNAPSHOT_VERSION = 1


class StateFileError(RuntimeError):
    """Raised when a saved state file cannot be read; the desk refuses to start rather than overwrite it."""


@dataclass
class Snapshot:
    """Everything the desk learns while it runs."""

    feed: list[tuple[Document, str]]  # unscreened document + raw submitted text
    results: dict[str, dict[str, Any]]  # latest report per ticker
    ledger: list[dict[str, Any]]  # every forecast made, oldest first
    next_feed_id: int


def encode(snapshot: Snapshot) -> str:
    """Serialize a snapshot to JSON text."""
    return json.dumps(
        {
            "version": SNAPSHOT_VERSION,
            "next_feed_id": snapshot.next_feed_id,
            "feed": [{"document": doc.to_dict(), "raw": raw} for doc, raw in snapshot.feed],
            "results": snapshot.results,
            "ledger": snapshot.ledger,
        },
        ensure_ascii=False,
    )


def write(path: Path, text: str) -> None:
    """Write through a temporary file, so a crash mid-write leaves the previous state in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def load(path: Path) -> Snapshot | None:
    """Read the saved state, or return None if there is none yet. A damaged file stops start-up loudly."""
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        version = data["version"]
        snapshot = Snapshot(
            feed=[(Document.from_dict(item["document"]), str(item["raw"])) for item in data["feed"]],
            results=dict(data["results"]),
            ledger=list(data["ledger"]),
            next_feed_id=int(data["next_feed_id"]),
        )
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise StateFileError(f"Could not read saved state from {path}: {exc}") from exc
    if version != SNAPSHOT_VERSION:
        raise StateFileError(f"{path} holds state version {version}; this desk reads version {SNAPSHOT_VERSION}")
    return snapshot
