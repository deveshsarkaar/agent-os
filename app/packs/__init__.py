"""Industry packs: versioned config that turns the one platform engine into a vertical.

Only enabled packs are offered during onboarding. We start with real estate alone
(`ENABLED_PACKS=real_estate`) and add verticals by config, never by new code paths.
"""
import json
import logging as _logging
import os
import re as _re
from functools import lru_cache
from typing import Any, Dict, List

PACK_DIR = os.path.dirname(os.path.abspath(__file__))
REQUIRED = ("key", "name", "version", "departments", "kpis")


class PackError(ValueError):
    pass


def validate(pack: Dict[str, Any]) -> Dict[str, Any]:
    for field in REQUIRED:
        if field not in pack or pack[field] in (None, "", [], {}):
            raise PackError("pack missing required field: %s" % field)
    if not isinstance(pack["departments"], list):
        raise PackError("departments must be a list")
    seen = set()
    for dept in pack["departments"]:
        for field in ("key", "name", "agents"):
            if not dept.get(field):
                raise PackError("department missing %s" % field)
        if dept["key"] in seen:
            raise PackError("duplicate department key: %s" % dept["key"])
        seen.add(dept["key"])
        for agent in dept["agents"]:
            for field in ("name", "role"):
                if not agent.get(field):
                    raise PackError("agent in %s missing %s" % (dept["key"], field))
            agent.setdefault("tools", [])
            agent.setdefault("skills", [])
    pack.setdefault("decisions", [])
    pack.setdefault("policy", {})
    return pack


def _all_pack_keys() -> List[str]:
    return sorted(f[:-5] for f in os.listdir(PACK_DIR) if f.endswith(".json"))


@lru_cache(maxsize=64)
def list_packs() -> List[str]:
    """Packs offered to new tenants, filtered by ENABLED_PACKS when it is set."""
    available = _all_pack_keys()
    configured = os.getenv("ENABLED_PACKS", "").strip()
    if not configured:
        return available
    wanted = [item.strip() for item in configured.split(",") if item.strip()]
    return [key for key in wanted if key in available]


def default_pack() -> str:
    """The pack used when a request does not name one. Real estate is the pilot."""
    return os.getenv("DEFAULT_PACK", "real_estate")


def load_pack(key: str) -> Dict[str, Any]:
    path = os.path.join(PACK_DIR, "%s.json" % key)
    if not os.path.exists(path):
        raise PackError("unknown pack: %s" % key)
    with open(path, "r", encoding="utf-8") as handle:
        return validate(json.load(handle))

# --- Pack validation (Task 5) ---
_log = _logging.getLogger(__name__)
COMPLIANCE_KEYWORDS = ("legal", "court", "refund", "fraud", "police")
KNOWN_KPIS = {"leads_new","first_reply_seconds","visits_booked","cost_per_lead","appointments_booked","no_show_rate","pending_approvals","posts_published","inbound_replies","cpl","approval_pending","leads_today","approvals_waiting"}
KNOWN_STEPS = {"validate","decide","reply","qualify","book","notify_human","confirm","remind","report","draft","approval","publish","research","send","approval_step"}
_SEMVER = _re.compile(r"^\d+\.\d+\.\d+$")

def validate_pack(pack, registered_steps=None):
    key = pack.get("key", "<unknown>")
    validate(pack)
    if not _SEMVER.match(str(pack.get("version",""))):
        raise PackError(f"pack {key}: version must be semver")
    role_ids = []
    for dept in pack["departments"]:
        for agent in dept["agents"]:
            role_ids.append(agent.get("id") or (agent.get("name"),agent.get("role")))
    if len(role_ids) != len(set(role_ids)):
        raise PackError(f"pack {key}: duplicate role id")
    steps_allowed = set(registered_steps) if registered_steps else KNOWN_STEPS
    for wf in pack.get("workflows", []):
        steps = wf.get("steps", [])
        for step in steps:
            if step not in steps_allowed:
                raise PackError(f"pack {key}: workflow step not registered: {step}")
        for step in wf.get("approval_steps", []):
            if step not in steps:
                raise PackError(f"pack {key}: approval step not in steps: {step}")
    for kpi in pack.get("kpis", []):
        name = kpi.get("key") if isinstance(kpi, dict) else kpi
        formula = kpi.get("formula") if isinstance(kpi, dict) else None
        if formula is not None and not _re.fullmatch(r"[a-z0-9_+\-*/() .]+", str(formula)):
            raise PackError(f"pack {key}: KPI formula not computable: {name}")
        if formula is None and name not in KNOWN_KPIS:
            raise PackError(f"pack {key}: KPI not computable from stored rows: {name}")
    for tmpl in pack.get("templates", []):
        text = tmpl.get("text","") if isinstance(tmpl, dict) else str(tmpl)
        if _re.search(r"\{\{?\s*\}\}|\{\w*$", text):
            raise PackError(f"pack {key}: template has unfilled slot")
    compliance = pack.get("compliance_keywords")
    if compliance is not None:
        missing = [k for k in COMPLIANCE_KEYWORDS if k not in [str(c).lower() for c in compliance]]
        if missing:
            raise PackError(f"pack {key}: compliance keywords missing {missing}")
    return pack

def load_all_packs(production=False):
    out = {}
    for key in _all_pack_keys():
        try:
            out[key] = validate_pack(load_pack(key))
        except PackError:
            if not production:
                raise
            _log.exception("skipping broken pack %s", key)
    return out

# --- Generic pack engine (TASK 2A) ---
from .engine import (  # noqa: E402,F401
    CompiledPackGraph,
    KpiCollector,
    PackGraph,
    PackRunError,
    PackRunner,
    load_pack_file,
    load_pack_json,
    load_runner_pack,
    normalize_pack,
    parse_pack,
    validate_engine_pack,
)
