"""Load optional sample conversations for an installed industry pack."""

import json
import re
from pathlib import Path
from typing import Any

from app.packs import PACK_DIR, PackError

SAMPLE_DIR = Path(PACK_DIR) / "samples"
_FIELDS = {"id", "channel", "language", "incoming", "intent", "expected_reply_points", "must_not"}
_CHANNELS = ("whatsapp", "web", "voice")
_LANGUAGES = ("en", "hi", "hinglish")
_INTENTS = ("enquiry", "booking", "price", "complaint", "emergency")


def _text_list(value: Any, minimum: int, maximum: int | None = None) -> bool:
    return (
        isinstance(value, list)
        and len(value) >= minimum
        and (maximum is None or len(value) <= maximum)
        and all(isinstance(item, str) and item.strip() for item in value)
    )


def load_samples(slug: str) -> list[dict[str, Any]]:
    """Return six samples, or an empty list for a pack not yet covered.

    Unknown pack slugs and present but invalid sample files raise PackError.
    """
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", slug):
        raise PackError("invalid sample pack slug")
    if not (Path(PACK_DIR) / f"{slug}.json").is_file():
        raise PackError(f"unknown pack: {slug}")

    try:
        raw = (SAMPLE_DIR / f"{slug}.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError) as exc:
        raise PackError(f"cannot read samples for {slug}") from exc
    try:
        rows = json.loads(raw)
    except ValueError as exc:
        raise PackError(f"invalid sample JSON for {slug}") from exc
    if not isinstance(rows, list) or len(rows) != 6:
        raise PackError(f"{slug}: expected six sample conversations")

    seen: set[str] = set()
    for position, row in enumerate(rows, start=1):
        label = f"{slug}: sample {position}"
        if not isinstance(row, dict) or row.keys() != _FIELDS:
            raise PackError(f"{label}: invalid fields")
        sample_id = row["id"]
        if not isinstance(sample_id, str) or not sample_id.strip() or sample_id in seen:
            raise PackError(f"{label}: missing or duplicate id")
        seen.add(sample_id)
        for field, choices in (("channel", _CHANNELS), ("language", _LANGUAGES), ("intent", _INTENTS)):
            if row[field] not in choices:
                raise PackError(f"{label}: invalid {field}")
        for field, minimum, maximum in (("incoming", 1, 3), ("expected_reply_points", 2, 4), ("must_not", 1, None)):
            if not _text_list(row[field], minimum, maximum):
                raise PackError(f"{label}: invalid {field}")
    return rows
