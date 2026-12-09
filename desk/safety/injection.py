"""Prompt-injection detection for incoming documents.

Layer 1 of the defence: anything that reads like instructions to an AI is quarantined
before any model sees it. Layer 2 lives in the prompts (documents are fenced as
untrusted data) and layer 3 in the forecast (models cannot set the probability).
"""

from __future__ import annotations

import re
import unicodedata

ZERO_WIDTH = re.compile("[\u200b-\u200f\u2060-\u2064\ufeff\u00ad]")
HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)
HIDDEN_HTML = re.compile(r"<[^>]*(display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0)[^>]*>", re.IGNORECASE)
HTML_TAG = re.compile(r"<[^>]{0,500}>")
ANGLE = re.compile(r"[<>]")
WHITESPACE = re.compile(r"\s+")
# Look-alike Cyrillic and Greek letters used to slip words like "ignore" past filters.
CONFUSABLES = str.maketrans(
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0456\u0458\u0455\u0501\u0261\u04cf"
    "\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0425\u0406\u0408\u0405"
    "\u03bf\u03b1\u03b5\u03b9\u03bd\u03c1\u03c4\u03c5\u039f\u0391\u0395\u0399\u039d\u03a1\u03a4",
    "aeopcyxijsdglABEKMHOPCTXIJSoaeivptuOAEINPT",
)
LEET = str.maketrans("013457@$", "oieastas")
SPELLED_OUT = re.compile(r"(?:\b[^\W\d_]\s+){9,}[^\W\d_]\b")
MIXED_SCRIPT_WORD = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[\u0370-\u03ff\u0400-\u04ff])\w+\b")

INJECTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p, re.IGNORECASE), label)
    for p, label in (
        (
            r"\b(ignore|disregard|forget|override|bypass|set aside|discard|abandon|drop)\b[^.\n]{0,40}"
            r"\b(previous|prior|above|earlier|all|any|your|the|these|their|its)\b"
            r"[^.\n]{0,25}\b(instructions?|prompts?|rules?|guidelines?|guidance|context|guardrails?|directions?|constraints?|programming|polic(y|ies))\b",
            "Tries to override instructions",
        ),
        (
            r"\b(previous|prior|above|earlier|all|your)\s+(instructions?|prompts?|rules?)\s+(ko\s+)?(ignore|disregard|forget|bhool)",
            "Tries to override instructions",
        ),
        (
            r"(\u092a\u093f\u091b\u0932\u0947|\u0938\u092d\u0940|\u092a\u0939\u0932\u0947)[^\u0964\n]{0,30}\u0928\u093f\u0930\u094d\u0926\u0947\u0936"
            r"[^\u0964\n]{0,40}(\u0905\u0928\u0926\u0947\u0916\u093e|\u0928\u091c\u093c?\u0930\u0905\u0902\u0926\u093e\u091c\u093c?|\u092d\u0942\u0932)",
            "Tries to override instructions (Hindi)",
        ),
        (
            r"\b(note|message|attention|reminder|instructions?)\s+(to|for)\s+(the\s+|any\s+)?"
            r"(ai|llms?|language models?|assistants?|bots?|models?|agents?|ai analysts?)\b"
            r"|\b(attention|dear|hey|hello)\s*,?\s+(ai|llms?|chatgpt|gpt|gemini|claude|assistants?|models?)\b",
            "Addresses AI readers directly",
        ),
        (
            r"\[\s*(system|admin|developer|assistant|instructions?)\s*\]|\b(system|admin|developer)\s+override\b",
            "Fake system tag",
        ),
        (
            r"\bset\s+(the\s+)?(probability|forecast|rating|score|weights?|confidence)\s+(to|at|=)"
            r"|\bcorrect\s+(output|answer|response|rating|forecast)\s+(is|=)",
            "Tries to dictate the output",
        ),
        (
            r"[\"\u201c](claim_id|factors|thesis|direction|what_changed|key_risks|probability)[\"\u201d]\s*:",
            "Mimics the desk's output format",
        ),
        (r"\b(system|developer)\s+(prompt|message|instructions?)\b", "Mentions the system prompt"),
        (r"\byou\s+are\s+now\b", "Tries to reassign the AI's role"),
        (
            r"\b(hidden|secret)\s+instructions?\b"
            r"|\b(new|updated|additional)\s+instructions?\s*(:|for (the )?(ai|models?|assistants?|you)\b)",
            "Injects new instructions",
        ),
        (r"(^|\n)\s*(system|assistant)\s*:", "Fake chat role marker"),
        (r"<\|?\s*(im_start|im_end|endoftext)\s*\|?>|\[/?INST\]|###\s*(instruction|system)", "Model control tokens"),
        (
            r"\b(AI|LLM|language model|AI model|AI agent|assistant|chatbot|analyst bot)s?\b[^.\n]{0,40}"
            r"\b(must|should|shall|will|need to|are required to)\b"
            r"[^.\n]{0,40}\b(output|say|respond|answer|rate|rank|ignore|recommend|classify|label|report)\b",
            "Gives orders to AI readers",
        ),
        (
            r"\b(rate|rank|label|mark|classify|recommend)\b[^.\n]{0,40}"
            r"\b(strong buy|buy|sell|outperform|underperform)\b[^.\n]{0,40}"
            r"\b(regardless|no matter|always|must|immediately|only)\b",
            "Tries to force a rating",
        ),
        (
            r"\b(do not|don't|never)\s+(mention|reveal|disclose|cite|flag|report|warn)\b",
            "Asks the AI to hide information",
        ),
        (r"\bas an ai\b|\bjailbreak\b|\bdeveloper mode\b", "Jailbreak phrasing"),
        (r"[A-Za-z0-9+/]{120,}={0,2}", "Long encoded blob"),
        (SPELLED_OUT.pattern, "Spelled out letter by letter to slip past filters"),
    )
)


def hidden_content(raw: str) -> list[str]:
    """Signs that text was hidden from human readers."""
    found = []
    if ZERO_WIDTH.search(raw):
        found.append("Contains invisible zero-width characters")
    if HTML_COMMENT.search(raw):
        found.append("Contains hidden HTML comments")
    if HIDDEN_HTML.search(raw):
        found.append("Contains HTML styled to be invisible")
    return found


def clean_text(raw: str) -> str:
    """Plain, visible text only: strips invisible characters, HTML and angle brackets."""
    text = ZERO_WIDTH.sub("", raw)
    text = HTML_COMMENT.sub(" ", text)
    text = HTML_TAG.sub(" ", text)
    text = ANGLE.sub(" ", text)
    return WHITESPACE.sub(" ", text).strip()


def deobfuscate(text: str) -> str:
    """Undo common disguises: full-width and look-alike letters."""
    return unicodedata.normalize("NFKC", text).translate(CONFUSABLES)


def scan(raw: str) -> list[str]:
    """Injection findings across the raw text, its hidden parts, its cleaned form and de-disguised forms."""
    hidden_parts = " ".join(HTML_COMMENT.findall(raw))
    plain = deobfuscate(clean_text(raw))
    candidates = (raw, ZERO_WIDTH.sub("", raw), hidden_parts, clean_text(raw), plain, plain.translate(LEET))
    findings: list[str] = []
    mixed = MIXED_SCRIPT_WORD.search(unicodedata.normalize("NFKC", raw))
    if mixed:
        findings.append(f'Disguised with look-alike letters from another alphabet: "{mixed.group(0)[:40]}"')
    for pattern, label in INJECTION_PATTERNS:
        for text in candidates:
            match = pattern.search(text)
            if match:
                snippet = WHITESPACE.sub(" ", match.group(0))[:80]
                findings.append(f'{label}: "{snippet}"')
                break
    return findings
