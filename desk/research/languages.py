"""Languages the plain-language explanation can be written in, and a check that a reply really is."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    """A language the plain-language explanation can be written in."""

    label: str  # the language's own name, shown on its button
    prompt: str  # how the explainer is told to write
    script: str = ""  # Unicode range of its script; empty for English

    def written_in(self, text: str) -> bool:
        """Tell whether the text is mostly in this language's script (names and tickers may stay in Latin)."""
        if not self.script:
            return True
        return len(re.findall(f"[{self.script}]", text)) > len(re.findall("[A-Za-z]", text))


_KEEP = "keep company names, ticker symbols and every number exactly as given"
DEVANAGARI, BENGALI, TAMIL, TELUGU = "ऀ-ॿ", "ঀ-৿", "஀-௿", "ఀ-౿"
LANGUAGES = {
    "en": Language("English", "English"),
    "hi": Language("हिन्दी", f"Hindi (Devanagari script, simple everyday Hindi; {_KEEP})", DEVANAGARI),
    "bn": Language("বাংলা", f"Bengali (Bengali script, simple everyday Bengali; {_KEEP})", BENGALI),
    "mr": Language("मराठी", f"Marathi (Devanagari script, simple everyday Marathi; {_KEEP})", DEVANAGARI),
    "ta": Language("தமிழ்", f"Tamil (Tamil script, simple everyday Tamil; {_KEEP})", TAMIL),
    "te": Language("తెలుగు", f"Telugu (Telugu script, simple everyday Telugu; {_KEEP})", TELUGU),
}
