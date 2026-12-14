"""Citation support: what the answer claims must be in the paragraphs it cites.

Deterministic token check:
- Numbers: every number in the answer ($1.2 billion, 4.7%, 1,234, 36 basis points, 2026)
  must appear, in the same canonical form, in at least one cited paragraph. Canonical form
  strips "$" and thousands commas and keeps the scale word or percent sign, so "$1.2 billion"
  matches "$1.2 billion" but not "$1.3 billion" or "$1.2 million".
- Quoted phrases: every phrase in double quotes must appear (case-insensitive, whitespace-
  and quote-normalized) in at least one cited paragraph.
- A non-refused answer with zero citations fails.
Citation labels like [C2] are removed before extraction. Refused answers pass trivially.
The result lists every unsupported token, so a failure is explainable.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

LABEL = re.compile(r"\[?\bC\d+\b\]?")
NUMBER = re.compile(
    r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|percent\b|billion\b|million\b|thousand\b|bn\b|mm\b)?",
    re.I,
)
QUOTE = re.compile(r'"([^"]{3,}?)"')
SCALE = {
    "percent": "%",
    "%": "%",
    "billion": "billion",
    "bn": "billion",
    "million": "million",
    "mm": "million",
    "thousand": "thousand",
}


@dataclass
class SupportResult:
    supported: bool
    unsupported: list[str] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)
    reason: str = ""


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-", " ": " "}))
    return re.sub(r"\s+", " ", text).strip()


def numbers(text: str) -> list[tuple[str, str]]:
    """[(surface text, canonical form)] for every number in the text."""
    out = []
    for m in NUMBER.finditer(_norm(text)):
        whole, frac, unit = m.group(1), m.group(2) or "", (m.group(3) or "").lower()
        canon = whole.replace(",", "") + frac
        canon = canon.lstrip("0") or "0" if "." not in canon else canon
        out.append((m.group(0).strip(), canon + ("|" + SCALE[unit] if unit else "")))
    return out


def quotes(text: str) -> list[str]:
    return [q.strip() for q in QUOTE.findall(_norm(text)) if len(q.split()) >= 2]


def check_support(answer: str, cited_texts: list[str], refused: bool = False) -> SupportResult:
    if refused:
        return SupportResult(True, reason="refused")
    if not cited_texts:
        return SupportResult(False, reason="non-refused answer with zero citations")
    body = LABEL.sub(" ", answer)
    pool_numbers = {canon for t in cited_texts for _, canon in numbers(t)}
    pool_text = " ".join(_norm(t).lower() for t in cited_texts)
    unsupported, checked = [], []
    for surface, canon in numbers(body):
        checked.append(surface)
        if canon not in pool_numbers:
            unsupported.append(surface)
    for q in quotes(body):
        checked.append(f'"{q}"')
        if q.lower() not in pool_text:
            unsupported.append(f'"{q}"')
    return SupportResult(not unsupported, unsupported, checked, "" if not unsupported else "unsupported tokens")
