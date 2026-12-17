"""Industry packs: versioned config that turns the one platform engine into a vertical.

No industry logic lives in code paths. A pack declares departments, agents, the tools
they may use, the KPIs the dashboard shows, and which Jev decision types are enabled.
"""
import json
import os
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


def load_pack(key: str) -> Dict[str, Any]:
    path = os.path.join(PACK_DIR, "%s.json" % key)
    if not os.path.exists(path):
        raise PackError("unknown pack: %s" % key)
    with open(path, "r", encoding="utf-8") as handle:
        return validate(json.load(handle))


@lru_cache(maxsize=64)
def list_packs() -> List[str]:
    return sorted(f[:-5] for f in os.listdir(PACK_DIR) if f.endswith(".json"))
