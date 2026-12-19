"""Load optional, display-only metadata for installed industry packs.

This module does not wire profiles into any routes or change pack behaviour.
"""

import json
import re
from pathlib import Path
from typing import Any

from app.packs import PACK_DIR, PackError, load_pack

UI_DIR = Path(PACK_DIR) / "ui"
_FIELDS = {"pack_key", "dashboard_title", "leads", "department_labels", "kpi_labels"}
_LEADS_FIELDS = {"title", "empty_title", "empty_description"}


def _plain_text(value: Any, limit: int) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and value == value.strip()
        and all(char.isprintable() and char not in "<>" for char in value)
    )


def _labels(value: Any, keys: set[str]) -> bool:
    return isinstance(value, dict) and value.keys() == keys and all(
        _plain_text(label, 60) for label in value.values()
    )


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate UI profile field")
        result[key] = value
    return result


def load_ui_profile(slug: str) -> dict[str, Any] | None:
    """Return a validated UI profile, or None for a known pack with no profile.

    Unknown packs and unreadable or invalid profiles raise PackError. Labels
    refer to pack department and KPI keys; they do not define actions or values.
    """
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", slug):
        raise PackError("invalid UI pack slug")
    pack = load_pack(slug)
    try:
        raw = (UI_DIR / f"{slug}.json").read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise PackError(f"cannot read UI profile for {slug}") from exc
    try:
        profile = json.loads(raw, object_pairs_hook=_unique_fields)
    except ValueError as exc:
        raise PackError(f"invalid UI profile JSON for {slug}") from exc

    if not isinstance(profile, dict) or profile.keys() != _FIELDS or profile["pack_key"] != slug:
        raise PackError(f"{slug}: invalid UI profile fields or pack key")
    if not _plain_text(profile["dashboard_title"], 60):
        raise PackError(f"{slug}: invalid dashboard title")
    leads = profile["leads"]
    if not isinstance(leads, dict) or leads.keys() != _LEADS_FIELDS or not all(
        _plain_text(leads[field], 140 if field == "empty_description" else 60)
        for field in _LEADS_FIELDS
    ):
        raise PackError(f"{slug}: invalid leads copy")
    if not _labels(profile["department_labels"], {department["key"] for department in pack["departments"]}):
        raise PackError(f"{slug}: department labels do not match the pack")
    if not _labels(profile["kpi_labels"], {kpi["key"] if isinstance(kpi, dict) else kpi for kpi in pack["kpis"]}):
        raise PackError(f"{slug}: KPI labels do not match the pack")
    return profile
