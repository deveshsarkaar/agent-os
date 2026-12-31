"""Pack validation CLI: ``python -m app.packs.validate [path ...]``.

Two pack shapes are understood:

* the installed pack format used by every ``app/packs/<key>.json`` file
  (``key``/``name``/``version``/``departments``/``activities``/``kpis``/
  ``compliance_keywords``/``policy``), optionally carrying a
  ``workflow_config`` section, and
* a standalone generic workflow pack
  ``{pack_id, industry, version, agents, tools, kpis, workflows}`` where
  agents reference tool/KPI ids and workflow steps reference agent/tool ids
  and point at the next step id (or ``null`` for the last step).

The ``workflow_config`` section of an installed pack uses that same generic
schema, so the workflow engine (built separately) can consume either shape
without knowing which file it came from. This module never imports the
engine and the engine never needs this module at runtime: validation is a
build/CI gate, execution is the engine's job.

Exit codes: 0 = every pack valid, 1 = validation errors found,
2 = usage error or an unreadable / unparseable file.
With no paths, the five industry packs (clinic, coaching, restaurant,
legal, ecommerce) are validated with ``--require-workflows`` implied.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable, List, Optional, Sequence

PACK_DIR = Path(__file__).resolve().parent
INDUSTRY_PACKS = ("clinic", "coaching", "restaurant", "legal", "ecommerce")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_COMPLIANCE_DEFAULTS = ("legal", "court", "refund", "fraud", "police")


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _ids(rows: Any, label: str, errors: List[str],
         id_field: str = "id") -> List[str]:
    """Collect ids from a list of dicts, reporting shape/duplicate errors."""
    found: List[str] = []
    if not isinstance(rows, list) or not rows:
        errors.append("%s must be a non-empty list" % label)
        return found
    for index, row in enumerate(rows):
        where = "%s[%d]" % (label, index)
        if not isinstance(row, dict):
            errors.append("%s must be an object" % where)
            continue
        row_id = row.get(id_field)
        if not _text(row_id):
            errors.append("%s missing %s" % (where, id_field))
            continue
        if not _ID.match(row_id):
            errors.append("%s id %r must be lowercase snake_case" % (where, row_id))
        if row_id in found:
            errors.append("duplicate %s id: %s" % (label, row_id))
        found.append(row_id)
    return found


def _refs(values: Any, known: Iterable[str], label: str,
          errors: List[str]) -> None:
    if not isinstance(values, list):
        errors.append("%s must be a list of ids" % label)
        return
    known_set = set(known)
    for value in values:
        if not _text(value):
            errors.append("%s contains a non-string id: %r" % (label, value))
        elif value not in known_set:
            errors.append("%s references unknown id: %s" % (label, value))
    if len(values) != len(set(v for v in values if _text(v))):
        errors.append("%s contains duplicate ids" % label)


def validate_workflow_config(config: Any, label: str = "workflow_config") -> List[str]:
    """Validate one generic workflow pack/section. Returns error strings."""
    errors: List[str] = []
    if not isinstance(config, dict):
        return ["%s must be an object" % label]
    for field in ("pack_id", "industry"):
        if not _text(config.get(field)):
            errors.append("%s missing %s" % (label, field))
    if _text(config.get("pack_id")) and not _ID.match(config["pack_id"]):
        errors.append("%s pack_id %r must be lowercase snake_case"
                      % (label, config["pack_id"]))
    if not _SEMVER.match(str(config.get("version", ""))):
        errors.append("%s version must be semver (x.y.z)" % label)

    agent_ids = _ids(config.get("agents"), label + ".agents", errors)
    tool_ids = _ids(config.get("tools"), label + ".tools", errors)
    kpi_ids = _ids(config.get("kpis"), label + ".kpis", errors)
    workflow_ids = _ids(config.get("workflows"), label + ".workflows", errors)

    for agent in config.get("agents") or []:
        if not isinstance(agent, dict) or not _text(agent.get("id")):
            continue
        where = "%s agent %s" % (label, agent["id"])
        for field in ("name", "role"):
            if not _text(agent.get(field)):
                errors.append("%s missing %s" % (where, field))
        _refs(agent.get("tools"), tool_ids, where + " tools", errors)
        _refs(agent.get("kpis"), kpi_ids, where + " kpis", errors)
    for tool in config.get("tools") or []:
        if not isinstance(tool, dict) or not _text(tool.get("id")):
            continue
        for field in ("name", "description"):
            if not _text(tool.get(field)):
                errors.append("%s tool %s missing %s" % (label, tool["id"], field))
    for kpi in config.get("kpis") or []:
        if not isinstance(kpi, dict) or not _text(kpi.get("id")):
            continue
        if not _text(kpi.get("name")):
            errors.append("%s kpi %s missing name" % (label, kpi["id"]))
        target = kpi.get("target")
        if isinstance(target, bool) or not isinstance(target, (int, float)):
            errors.append("%s kpi %s target must be a number" % (label, kpi["id"]))

    workflows = config.get("workflows")
    if isinstance(workflows, list):
        for workflow in workflows:
            if not isinstance(workflow, dict) or not _text(workflow.get("id")):
                continue
            where = "%s workflow %s" % (label, workflow["id"])
            if not _text(workflow.get("name")):
                errors.append("%s missing name" % where)
            steps = workflow.get("steps")
            step_ids = _ids(steps, where + " steps", errors)
            if not isinstance(steps, list):
                continue
            by_id = {s["id"]: s for s in steps
                     if isinstance(s, dict) and _text(s.get("id"))}
            for step in steps:
                if not isinstance(step, dict) or not _text(step.get("id")):
                    continue
                step_where = "%s step %s" % (where, step["id"])
                if step.get("agent") not in agent_ids:
                    errors.append("%s references unknown agent: %r"
                                  % (step_where, step.get("agent")))
                if step.get("tool") not in tool_ids:
                    errors.append("%s references unknown tool: %r"
                                  % (step_where, step.get("tool")))
                if "next" not in step:
                    errors.append("%s missing next pointer" % step_where)
                elif step["next"] is not None and step["next"] not in step_ids:
                    errors.append("%s next points at unknown step: %r"
                                  % (step_where, step["next"]))
            # Walk the next chain from the first step: it must terminate,
            # never cycle, and reach every step exactly once.
            if step_ids:
                seen: List[str] = []
                cursor: Optional[str] = step_ids[0]
                while cursor is not None and cursor in by_id:
                    if cursor in seen:
                        errors.append("%s next chain cycles at step %s"
                                      % (where, cursor))
                        break
                    seen.append(cursor)
                    cursor = by_id[cursor].get("next")
                unreachable = [s for s in step_ids if s not in seen]
                if unreachable and not any("cycles" in e for e in errors):
                    errors.append("%s steps unreachable from first step: %s"
                                  % (where, ", ".join(unreachable)))
    _ = workflow_ids  # duplicate workflow ids already reported by _ids
    return errors


def _kpi_key(kpi: Any) -> Optional[str]:
    if isinstance(kpi, str):
        return kpi
    if isinstance(kpi, dict):
        return kpi.get("key") or kpi.get("id")
    return None


def validate_installed_pack(pack: Any, stem: Optional[str] = None,
                            require_workflows: bool = False) -> List[str]:
    """Validate the installed pack format plus its workflow_config section."""
    errors: List[str] = []
    if not isinstance(pack, dict):
        return ["pack must be a JSON object"]
    for field in ("key", "name", "currency", "timezone"):
        if not _text(pack.get(field)):
            errors.append("pack missing %s" % field)
    if stem is not None and _text(pack.get("key")) and pack["key"] != stem:
        errors.append("pack key %r does not match file name %r"
                      % (pack["key"], stem))
    if not _SEMVER.match(str(pack.get("version", ""))):
        errors.append("pack version must be semver (x.y.z)")

    departments = pack.get("departments")
    dept_keys: List[str] = []
    dept_agents = {}
    if not isinstance(departments, list) or not departments:
        errors.append("departments must be a non-empty list")
        departments = []
    for dept in departments:
        if not isinstance(dept, dict):
            errors.append("department must be an object")
            continue
        key = dept.get("key") or dept.get("id")
        if not _text(key) or not _text(dept.get("name")):
            errors.append("department missing key/name: %r" % (key,))
            continue
        if key in dept_keys:
            errors.append("duplicate department key: %s" % key)
        dept_keys.append(key)
        agents = dept.get("agents")
        if not isinstance(agents, list) or not agents:
            errors.append("department %s agents must be a non-empty list" % key)
            continue
        for agent in agents:
            if not isinstance(agent, dict):
                errors.append("department %s agent must be an object" % key)
                continue
            for field in ("name", "role"):
                if not _text(agent.get(field)):
                    errors.append("agent in %s missing %s" % (key, field))
            agent_id = agent.get("id")
            if _text(agent_id):
                if agent_id in dept_agents:
                    errors.append("duplicate agent id: %s" % agent_id)
                dept_agents[agent_id] = agent
            if not isinstance(agent.get("tools", []), list):
                errors.append("agent %s tools must be a list"
                              % (agent_id or agent.get("name"),))

    kpis = pack.get("kpis")
    if not isinstance(kpis, list) or not kpis:
        errors.append("kpis must be a non-empty list")
        kpis = []
    kpi_keys = [k for k in (_kpi_key(kpi) for kpi in kpis) if _text(k)]
    if len(kpi_keys) != len(kpis):
        errors.append("every kpi needs a key")
    if len(kpi_keys) != len(set(kpi_keys)):
        errors.append("duplicate kpi key")

    activities = pack.get("activities") or []
    if not isinstance(activities, list):
        errors.append("activities must be a list")
        activities = []
    slugs: List[str] = []
    for activity in activities:
        if not isinstance(activity, dict):
            errors.append("activity must be an object")
            continue
        slug = activity.get("slug") or activity.get("key")
        if not _text(slug):
            errors.append("activity missing slug")
            continue
        if slug in slugs:
            errors.append("duplicate activity slug: %s" % slug)
        slugs.append(slug)
        _refs(activity.get("departments"), dept_keys,
              "activity %s departments" % slug, errors)

    compliance = pack.get("compliance_keywords")
    if compliance is not None:
        lowered = [str(c).lower() for c in compliance] \
            if isinstance(compliance, list) else []
        missing = [k for k in _COMPLIANCE_DEFAULTS if k not in lowered]
        if missing:
            errors.append("compliance_keywords missing %s" % ", ".join(missing))

    config = pack.get("workflow_config")
    if config is None:
        if require_workflows:
            errors.append("pack missing workflow_config section")
        return errors
    errors.extend(validate_workflow_config(config))
    if isinstance(config, dict):
        if _text(pack.get("key")) and config.get("pack_id") != pack["key"]:
            errors.append("workflow_config pack_id %r does not match pack key %r"
                          % (config.get("pack_id"), pack["key"]))
        # Workflow agents/KPIs must be the pack's own roster and metrics,
        # not a second invented set that can drift from departments/kpis.
        for agent in config.get("agents") or []:
            if not isinstance(agent, dict) or not _text(agent.get("id")):
                continue
            roster = dept_agents.get(agent["id"])
            if roster is None:
                errors.append("workflow_config agent %s is not in departments"
                              % agent["id"])
            elif (roster.get("name"), roster.get("role")) != \
                    (agent.get("name"), agent.get("role")):
                errors.append("workflow_config agent %s name/role differs "
                              "from departments" % agent["id"])
        for kpi in config.get("kpis") or []:
            if isinstance(kpi, dict) and _text(kpi.get("id")) \
                    and kpi["id"] not in kpi_keys:
                errors.append("workflow_config kpi %s is not in pack kpis"
                              % kpi["id"])
    return errors


def validate_pack_data(pack: Any, stem: Optional[str] = None,
                       require_workflows: bool = False) -> List[str]:
    """Dispatch on shape: generic workflow pack vs installed pack format."""
    if isinstance(pack, dict) and "pack_id" in pack and "key" not in pack:
        return validate_workflow_config(pack, label="pack")
    return validate_installed_pack(pack, stem=stem,
                                   require_workflows=require_workflows)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.packs.validate",
        description="Validate industry pack JSON files.")
    parser.add_argument("paths", nargs="*", help="pack JSON files to validate "
                        "(default: the five industry packs)")
    parser.add_argument("--require-workflows", action="store_true",
                        help="fail installed packs without a workflow_config "
                             "section")
    args = parser.parse_args(argv)

    paths = [Path(p) for p in args.paths]
    require = args.require_workflows
    if not paths:
        paths = [PACK_DIR / (key + ".json") for key in INDUSTRY_PACKS]
        require = True

    exit_code = 0
    for path in paths:
        try:
            pack = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, ValueError) as exc:
            print("ERROR %s: cannot read pack JSON: %s" % (path, exc),
                  file=sys.stderr)
            exit_code = 2
            continue
        errors = validate_pack_data(pack, stem=path.stem,
                                    require_workflows=require)
        if errors:
            for error in errors:
                print("ERROR %s: %s" % (path, error), file=sys.stderr)
            if exit_code == 0:
                exit_code = 1
        else:
            print("OK %s" % path)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
