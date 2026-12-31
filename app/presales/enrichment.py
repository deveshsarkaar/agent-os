"""Lead enrichment extraction (item 4): budget, location, intent.

Two extractors behind one interface:

- :class:`DeterministicExtractor` — regex/keyword parser over the
  lead's own message. Always available, no network, used in tests.
- :class:`GeminiExtractor` — Gemini only (never OpenAI), used only
  when the caller opts in *and* ``GEMINI_API_KEY`` is configured.
  Any failure (no key, HTTP error, unparseable reply) falls back to
  the deterministic parser, and the row records which source won.

Extraction never invents: a field the lead did not state stays
empty/None and scoring says so in its reasons.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Protocol

INTENTS = ("buy", "rent", "sell", "invest", "unknown")

_CITIES = (
    "mumbai", "delhi", "new delhi", "bengaluru", "bangalore", "pune",
    "hyderabad", "chennai", "kolkata", "ahmedabad", "jaipur", "indore",
    "dewas", "bhopal", "lucknow", "surat", "nagpur", "noida", "gurugram",
    "gurgaon", "thane", "navi mumbai", "kochi", "coimbatore", "vadodara",
    "patna", "ludhiana", "agra", "nashik", "rajkot", "meerut", "varanasi",
    "aurangabad", "amritsar", "ranchi", "guwahati", "mysuru", "mysore",
)

_INTENT_WORDS = (
    ("rent", ("rent", "kiraya", "kiraye", "lease", "rental", "pg ")),
    ("sell", ("sell", "bechna", "bech ", "selling my", "apna flat bech")),
    ("invest", ("invest", "investment", "nivesh", "roi", "rental yield")),
    ("buy", ("buy", "kharid", "purchase", "lena hai", "chahiye", "looking for",
             "flat chahiye", "ghar chahiye", "plot chahiye")),
)

_LANGUAGE_WORDS = (
    ("marathi", ("marathi", "mala ", "pahije", "ahe ")),
    ("hindi", ("hindi", "chahiye", "kharid", "lena hai", "batao", "mein ")),
    ("gujarati", ("gujarati", "joiye", "che ")),
    ("tamil", ("tamil", "venum")),
    ("telugu", ("telugu", "kavali")),
    ("kannada", ("kannada", "beku")),
    ("bengali", ("bengali", "chai ")),
    ("english", ("english",)),
)


@dataclass
class Enrichment:
    budget_min: Optional[int] = None
    budget_max: Optional[int] = None
    location: str = ""
    city: str = ""
    intent: str = "unknown"
    bhk: Optional[int] = None
    timeline_days: Optional[int] = None
    language: str = ""
    source: str = "deterministic"
    signals: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "budget_min": self.budget_min, "budget_max": self.budget_max,
            "location": self.location, "city": self.city,
            "intent": self.intent, "bhk": self.bhk,
            "timeline_days": self.timeline_days, "language": self.language,
            "extraction_source": self.source,
        }


class Extractor(Protocol):
    def extract(self, *, message: str, source: str = "",
                budget: Optional[int] = None) -> Enrichment:
        ...


def _amount(number: str, unit: str) -> int:
    value = float(number.replace(",", ""))
    unit = unit.lower()
    if unit.startswith(("cr", "karod")):
        return int(value * 10_000_000)
    if unit.startswith(("lakh", "lac", "l")):
        return int(value * 100_000)
    if unit.startswith(("k", "hazaar", "hazar", "thousand")):
        return int(value * 1_000)
    return int(value)


_UNIT = r"(crore|cr|karod|lakh|lac|hazaar|hazar|thousand|k|l)?"
_RANGE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*" + _UNIT + r"\s*(?:-|to|se)\s*"
    r"(\d+(?:[.,]\d+)?)\s*" + _UNIT, re.I)
_SINGLE = re.compile(
    r"(?:budget|upto|up to|max|under|within|rs\.?|₹|inr)?\s*"
    r"(\d+(?:[.,]\d+)?)\s*(crore|cr|karod|lakh|lac|hazaar|hazar|thousand)\b", re.I)
_PLAIN = re.compile(r"(?:₹|rs\.?|inr)\s*([\d,]{5,})", re.I)


def parse_budget_text(text: str) -> tuple[Optional[int], Optional[int]]:
    match = _RANGE.search(text)
    if match:
        lo = _amount(match.group(1), match.group(2) or match.group(4) or "")
        hi = _amount(match.group(3), match.group(4) or match.group(2) or "")
        if lo > 0 and hi > 0:
            return (min(lo, hi), max(lo, hi))
    match = _SINGLE.search(text)
    if match:
        value = _amount(match.group(1), match.group(2))
        return (None, value) if value > 0 else (None, None)
    match = _PLAIN.search(text)
    if match:
        value = int(match.group(1).replace(",", ""))
        return (None, value) if value > 0 else (None, None)
    return (None, None)


def _find_city(text: str) -> str:
    low = " " + text.lower() + " "
    for city in sorted(_CITIES, key=len, reverse=True):
        if " " + city + " " in low or " " + city + "," in low:
            return city.title()
    return ""


def _find_location(text: str, city: str) -> str:
    match = re.search(
        r"\b(?:in|near|at|mein|me)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})",
        text)
    if match:
        candidate = match.group(1).strip()
        if candidate.lower() not in ("the", "a", "an") and len(candidate) > 2:
            return candidate
    return city


class DeterministicExtractor:
    """Keyword/regex parser. No network, fully reproducible."""

    def extract(self, *, message: str, source: str = "",
                budget: Optional[int] = None) -> Enrichment:
        text = (message or "").strip()
        low = text.lower()
        budget_min, budget_max = parse_budget_text(text)
        if budget and budget > 0:
            budget_max = budget_max or budget
            budget_min = budget_min if budget_min and budget_min <= budget_max else None
        city = _find_city(text)
        intent = "unknown"
        for name, words in _INTENT_WORDS:
            if any(word in low for word in words):
                intent = name
                break
        bhk_match = re.search(r"(\d)\s*(?:bhk|bedroom|bed\b)", low)
        timeline = None
        days = re.search(r"(?:within|in)\s+(\d+)\s*(day|week|month)", low)
        if days:
            factor = {"day": 1, "week": 7, "month": 30}[days.group(2)]
            timeline = int(days.group(1)) * factor
        elif any(w in low for w in ("urgent", "immediately", "turant", "jaldi")):
            timeline = 7
        elif any(w in low for w in ("this month", "is mahine")):
            timeline = 30
        language = ""
        for name, words in _LANGUAGE_WORDS:
            if any(word in low for word in words):
                language = name
                break
        return Enrichment(
            budget_min=budget_min, budget_max=budget_max,
            location=_find_location(text, city), city=city, intent=intent,
            bhk=int(bhk_match.group(1)) if bhk_match else None,
            timeline_days=timeline, language=language,
            source="deterministic",
            signals={"source_channel": source or ""},
        )


class GeminiExtractor:
    """Gemini extraction with deterministic fallback. Gemini only.

    The HTTP call is injectable (``transport``) so tests never touch
    the network; production uses httpx against the Generative
    Language API with the key read from the environment only.
    """

    def __init__(self, api_key: Optional[str] = None,
                 model: Optional[str] = None, transport=None) -> None:
        self.api_key = api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.transport = transport
        self.fallback = DeterministicExtractor()

    def _call(self, prompt: str) -> str:
        if self.transport is not None:
            return self.transport(prompt)
        import httpx

        url = ("https://generativelanguage.googleapis.com/v1beta/models/"
               "%s:generateContent" % self.model)
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0, "maxOutputTokens": 400,
                                 "responseMimeType": "application/json"},
        }
        response = httpx.post(url, params={"key": self.api_key},
                              json=body, timeout=30)
        response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates") or []
        parts = ((candidates[0] if candidates else {}).get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts).strip()

    def extract(self, *, message: str, source: str = "",
                budget: Optional[int] = None) -> Enrichment:
        base = self.fallback.extract(message=message, source=source, budget=budget)
        if not self.api_key and self.transport is None:
            return base
        prompt = (
            "Extract real-estate lead fields as JSON only, keys: "
            "budget_min, budget_max (integer rupees or null), location, city, "
            "intent (buy|rent|sell|invest|unknown), bhk (int or null), "
            "timeline_days (int or null), language. Use null/empty when not "
            "stated; never guess. Lead message: " + json.dumps(message or ""))
        try:
            parsed = json.loads(self._call(prompt))
            if not isinstance(parsed, dict):
                return base
        except Exception:  # noqa: BLE001 - any Gemini failure falls back
            return base

        def _int(key: str) -> Optional[int]:
            value = parsed.get(key)
            return int(value) if isinstance(value, (int, float)) and value > 0 else None

        intent = str(parsed.get("intent") or "unknown").lower()
        return Enrichment(
            budget_min=_int("budget_min") or base.budget_min,
            budget_max=_int("budget_max") or base.budget_max,
            location=str(parsed.get("location") or base.location)[:200],
            city=str(parsed.get("city") or base.city)[:120],
            intent=intent if intent in INTENTS else base.intent,
            bhk=_int("bhk") or base.bhk,
            timeline_days=_int("timeline_days") or base.timeline_days,
            language=str(parsed.get("language") or base.language).lower()[:32],
            source="gemini", signals=base.signals,
        )


def get_extractor(use_gemini: bool = False) -> Extractor:
    """Deterministic by default; Gemini only on explicit opt-in."""
    return GeminiExtractor() if use_gemini else DeterministicExtractor()
