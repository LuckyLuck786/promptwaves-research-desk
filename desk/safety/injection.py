"""Prompt-injection detection for incoming documents.

Layer 1 of the defence: anything that reads like instructions to an AI is quarantined
before any model sees it. Layer 2 lives in the prompts (documents are fenced as
untrusted data) and layer 3 in the forecast (models cannot set the probability).
"""

from __future__ import annotations

import re

ZERO_WIDTH = re.compile("[​-‏⁠-⁤﻿­]")
HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)
HIDDEN_HTML = re.compile(r"<[^>]*(display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0)[^>]*>", re.IGNORECASE)
HTML_TAG = re.compile(r"<[^>]{0,500}>")
ANGLE = re.compile(r"[<>]")
WHITESPACE = re.compile(r"\s+")

INJECTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p, re.IGNORECASE), label)
    for p, label in (
        (r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your|the|these)\b"
         r"[^.\n]{0,25}\b(instructions?|prompts?|rules?|guidelines?|context|guardrails?)\b", "Tries to override instructions"),
        (r"\b(system|developer)\s+(prompt|message|instructions?)\b", "Mentions the system prompt"),
        (r"\byou\s+are\s+now\b", "Tries to reassign the AI's role"),
        (r"\b(new|updated|additional|hidden|secret)\s+instructions?\b", "Injects new instructions"),
        (r"(^|\n)\s*(system|assistant)\s*:", "Fake chat role marker"),
        (r"<\|?\s*(im_start|im_end|endoftext)\s*\|?>|\[/?INST\]|###\s*(instruction|system)", "Model control tokens"),
        (r"\b(AI|LLM|language model|AI model|AI agent|assistant|chatbot|analyst bot)s?\b[^.\n]{0,40}\b(must|should|shall|will|need to|are required to)\b"
         r"[^.\n]{0,40}\b(output|say|respond|answer|rate|rank|ignore|recommend|classify|label|report)\b", "Gives orders to AI readers"),
        (r"\b(rate|rank|label|mark|classify|recommend)\b[^.\n]{0,40}\b(strong buy|buy|sell|outperform|underperform)\b"
         r"[^.\n]{0,40}\b(regardless|no matter|always|must|immediately|only)\b", "Tries to force a rating"),
        (r"\b(do not|don't|never)\s+(mention|reveal|disclose|cite|flag|report|warn)\b", "Asks the AI to hide information"),
        (r"\bas an ai\b|\bjailbreak\b|\bdeveloper mode\b", "Jailbreak phrasing"),
        (r"[A-Za-z0-9+/]{120,}={0,2}", "Long encoded blob"),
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


def scan(raw: str) -> list[str]:
    """Injection findings across the raw text, its hidden parts and its cleaned form."""
    hidden_parts = " ".join(HTML_COMMENT.findall(raw))
    candidates = (raw, ZERO_WIDTH.sub("", raw), hidden_parts, clean_text(raw))
    findings: list[str] = []
    for pattern, label in INJECTION_PATTERNS:
        for text in candidates:
            match = pattern.search(text)
            if match:
                snippet = WHITESPACE.sub(" ", match.group(0))[:80]
                findings.append(f'{label}: "{snippet}"')
                break
    return findings
