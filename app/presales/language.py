"""Buyer-language selection: Hindi / Hinglish / English.

Deterministic and dependency-free: Devanagari script is Hindi, Roman
text carrying common Hindi words is Hinglish, everything else is
English.  An explicit buyer/operator preference always wins over
detection, and detection never overrides a language the buyer already
chose in an earlier message (the caller passes it as ``preferred``).
"""
from __future__ import annotations

import re
from typing import Optional

from . import LANGUAGES

_ALIASES = {
    "hi": "hi", "hindi": "hi", "hin": "hi",
    "hinglish": "hinglish", "hi-en": "hinglish", "roman-hindi": "hinglish",
    "en": "en", "english": "en", "eng": "en",
}

_HINGLISH_WORDS = frozenset({
    "aap", "aapka", "aapki", "aapke", "hai", "hain", "he", "ho", "hu",
    "hun", "kya", "kaise", "kab", "kahan", "kitna", "kitne", "kitni",
    "chahiye", "batao", "bataiye", "bata", "dikhao", "dikhaiye",
    "dekhna", "lena", "leni", "milega", "milegi", "karna", "karni",
    "karo", "kar", "mera", "meri", "mujhe", "hum", "hume", "nahi",
    "nahin", "haan", "ji", "bhai", "sahab", "ghar", "makaan", "makan",
    "plot", "flat", "bhk", "rate", "daam", "kimat", "keemat", "paisa",
    "paise", "lakh", "crore", "karod", "brochure", "bhej", "bhejo",
    "bhejiye", "visit", "aana", "aaunga", "aaungi", "kal", "aaj",
    "subah", "shaam", "sham", "dopahar", "baje", "theek", "thik",
    "accha", "acha", "dhanyavaad", "shukriya", "namaste", "namaskar",
    "kripya", "zaroor", "jarur", "abhi", "baad", "pehle", "phir",
    "aur", "ya", "to", "bhi", "se", "me", "mein", "par", "ka", "ki",
    "ke", "ko", "wala", "wali", "wale", "sasta", "mehenga", "naya",
    "purana", "ready", "kabza", "registry", "loan", "kisht", "emi",
})

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_WORD = re.compile(r"[a-z]+")


def normalize(value: Optional[str]) -> Optional[str]:
    """Map a free-form language label to hi/hinglish/en, else None."""
    if not value:
        return None
    return _ALIASES.get(str(value).strip().lower())


def detect(text: str, preferred: Optional[str] = None) -> str:
    """Pick the reply language for one buyer message."""
    chosen = normalize(preferred)
    if chosen in LANGUAGES:
        return chosen
    body = text or ""
    if _DEVANAGARI.search(body):
        return "hi"
    words = _WORD.findall(body.lower())
    if words:
        hits = sum(1 for word in words if word in _HINGLISH_WORDS)
        # One Hindi word in a short message, or a clear share of a
        # longer one, reads as Hinglish; a lone "ji" in a long English
        # paragraph does not flip the whole reply.
        if hits >= 2 or (hits == 1 and len(words) <= 6):
            return "hinglish"
    return "en"
