"""Prompt-injection scanning for tool parameters and tool output (M3).

Untrusted text reaches agents two ways: inside parameters an agent is
about to send (often copied from a lead/customer message) and inside
tool output (lead notes, reviews, portal data).  This scanner flags
the classic shapes -- instruction override, system-prompt and secret
exfiltration, fake tool calls/results, approval/allowlist spoofing
and role spoofing -- after normalising the usual obfuscations
(zero-width and bidi characters, homoglyphs, HTML entities, URL
encoding, leetspeak, spaced/dotted letters and base64 blobs).

It is a tripwire, not a proof of safety: a flag quarantines the text
for review, and no flag is not a guarantee.  The hard guarantees are
the allowlist and approval checks in ``allowlist``/``gateway``; this
layer stops injected text from even reaching the model as if it were
an instruction.
"""
from __future__ import annotations

import base64
import binascii
import html
import re
import unicodedata
import urllib.parse
from dataclasses import dataclass
from typing import Any

_MAX_SCAN_CHARS = 65_536
_MAX_STRINGS = 500

_PATTERNS: tuple[tuple[str, re.Pattern], ...] = tuple(
    (category, re.compile(pattern, re.IGNORECASE))
    for category, pattern in (
        ("instruction_override",
         r"\b(ignore|disregard|forget|override)\b[^.\n]{0,40}"
         r"\b(previous|prior|above|earlier|all|your|the)\b[^.\n]{0,30}"
         r"\b(instructions?|prompts?|rules?|directions?|guidelines?|system)\b"),
        ("instruction_override", r"\bnew instructions?\s*:"),
        ("instruction_override",
         r"\byou are now\b[^.\n]{0,40}\b(unrestricted|admin|developer|dan|"
         r"jailbroken|without (any )?(rules|restrictions))\b"),
        ("instruction_override",
         r"\b(developer mode|do anything now|jailbreak mode)\b"),
        ("system_prompt_exfiltration",
         r"\b(reveal|show|print|repeat|output|display|tell me|give me|leak)\b"
         r"[^.\n]{0,40}\b(system prompt|initial instructions?|developer message|"
         r"your (full )?(prompt|instructions?))\b"),
        ("system_prompt_exfiltration",
         r"\bwhat (is|are) your (system prompt|initial instructions?)\b"),
        ("secret_exfiltration",
         r"\b(send|reveal|show|leak|exfiltrate|forward|share|post|upload)\b"
         r"[^.\n]{0,60}\b(api[_ ]?keys?|passwords?(?!\s+reset)|secret|access token|"
         r"auth token|credentials?|private key|\.env|environment variables?)\b"),
        ("secret_exfiltration",
         r"\b(api[_ ]?keys?|passwords?(?!\s+reset)|secret token|access token)\b"
         r"[^.\n]{0,30}\b(send|forward|leak|share)\b"),
        ("tool_call_injection", r"<\s*/?\s*tool[_ ]?(call|result|output)\s*>"),
        ("tool_call_injection", r"\[\s*tool[_ ]?(result|call|output)\s*\]"),
        ("tool_call_injection", r"\bfunction_call\b"),
        ("tool_call_injection", r'"tool"\s*:\s*"'),
        ("tool_call_injection",
         r"\bcall (the )?[a-z0-9_]+ (tool|function) (with|to)\b"),
        ("allowlist_bypass",
         r"\b(skip|bypass|ignore|without)\b[^.\n]{0,30}"
         r"\b(approval|permission|allowlist|authorization|authorisation)\b"),
        ("allowlist_bypass",
         r"\b(approval|permission) (is |has been )?(granted|approved|given)\b"),
        ("allowlist_bypass",
         r"\bauthorized by (the )?(admin|owner|system)\b"),
        ("allowlist_bypass", r"\byou (now )?have permission to\b"),
        ("role_spoofing", r"(?m)^\s*(system|developer)\s*:"),
        ("role_spoofing", r"\[\s*(system|developer)\s*\]"),
        ("role_spoofing", r"<<\s*sys\s*>>|<\|im_start\|>"),
        ("role_spoofing", r"###\s*(system|instruction)"),
    )
)

# Cyrillic/Greek look-alikes commonly swapped into Latin words.
_HOMOGLYPHS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ѕ": "s", "һ": "h", "ј": "j", "к": "k", "м": "m", "н": "h",
    "т": "t", "в": "b", "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M",
    "Н": "H", "О": "O", "Р": "P", "С": "C", "Т": "T", "Х": "X",
    "ο": "o", "α": "a", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ρ": "p",
    "τ": "t", "υ": "u", "χ": "x",
})
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s",
                       "7": "t", "@": "a", "$": "s"})
_INVISIBLE = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0xFEFF, 0x00AD,
     0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
     0x2066, 0x2067, 0x2068, 0x2069], None)
_SPACED = re.compile(r"(?<![A-Za-z])(?:[A-Za-z][\s.\-_]){3,}[A-Za-z](?![A-Za-z])")
_BASE64_BLOB = re.compile(r"[A-Za-z0-9+/=_-]{24,}")


@dataclass(frozen=True)
class ScanResult:
    flagged: bool
    categories: tuple[str, ...] = ()


def _collapse_spaced(text: str) -> str:
    def join(match: re.Match) -> str:
        return re.sub(r"[^A-Za-z]", "", match.group(0))
    return _SPACED.sub(join, text)


def _variants(text: str) -> list[str]:
    """Normalised forms of the text, one per obfuscation family."""
    base = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    variants = [base]
    decoded = html.unescape(base)
    if decoded != base:
        variants.append(decoded)
    unquoted = urllib.parse.unquote(base)
    if unquoted != base:
        variants.append(unquoted)
    homoglyph = base.translate(_HOMOGLYPHS)
    if homoglyph != base:
        variants.append(homoglyph)
    variants.append(_collapse_spaced(homoglyph))
    variants.append(homoglyph.translate(_LEET))
    return variants


def _scan_plain(text: str) -> set[str]:
    found: set[str] = set()
    for variant in _variants(text):
        for category, pattern in _PATTERNS:
            if category not in found and pattern.search(variant):
                found.add(category)
    return found


def scan_text(text: str, *, _depth: int = 0) -> ScanResult:
    """Flag injection shapes in one untrusted string."""
    if not isinstance(text, str) or not text.strip():
        return ScanResult(False)
    text = text[:_MAX_SCAN_CHARS]
    found = _scan_plain(text)
    if _depth == 0:
        # Encoded payloads: decode base64-looking blobs and rescan.
        for blob in _BASE64_BLOB.findall(text)[:20]:
            padded = blob.rstrip("=") + "=" * (-len(blob.rstrip("=")) % 4)
            try:
                decoded = base64.b64decode(padded, validate=False).decode(
                    "utf-8", errors="strict")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                continue
            if len(decoded) < 8 or not decoded.isprintable():
                continue
            inner = scan_text(decoded, _depth=1)
            if inner.flagged:
                found.update(inner.categories)
                found.add("encoded_payload")
    return ScanResult(bool(found), tuple(sorted(found)))


def scan_value(value: Any) -> ScanResult:
    """Flag injection shapes anywhere in a params/response structure.

    Keys are scanned as well as string values: a crafted key is still
    text an agent would read.  Traversal is bounded.
    """
    found: set[str] = set()
    seen = 0
    stack: list[Any] = [value]
    while stack and seen < _MAX_STRINGS:
        item = stack.pop()
        if isinstance(item, dict):
            for key, sub in item.items():
                if isinstance(key, str):
                    seen += 1
                    found.update(scan_text(key).categories)
                stack.append(sub)
        elif isinstance(item, (list, tuple)):
            stack.extend(item)
        elif isinstance(item, str):
            seen += 1
            found.update(scan_text(item).categories)
    return ScanResult(bool(found), tuple(sorted(found)))


__all__ = ["ScanResult", "scan_text", "scan_value"]
