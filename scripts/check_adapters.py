"""Repo-wide self-check for the integration adapters.

Run it from the repository root:

    python scripts/check_adapters.py

It answers the questions a reviewer would otherwise check by hand:

* every adapter module in ``app/integrations/adapters/`` imports, and the
  ``ADAPTER`` it exposes is named after its module;
* the registry lists every one of those adapters exactly once, and lists
  nothing that has no module;
* every registered adapter has a manifest that validates against the published
  schema, and every tool carries an approval class;
* every tool name is prefixed with its adapter key and is unique across the
  package.

It reads the environment only through the adapters themselves (which check
presence, never validity) and never prints a credential value: only the names
of the variables an adapter declares.

Exit status is 0 when everything passes and 1 when any check finds a problem,
so it can run in CI or by hand.
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ADAPTERS_PACKAGE = "app.integrations.adapters"
#: Modules in the package that are not provider adapters.
NON_ADAPTER_MODULES = {"base", "manifest"}


@dataclass
class Report:
    problems: list[str]
    adapters: list[str]
    tools: int

    @property
    def ok(self) -> bool:
        return not self.problems


def _provider_modules() -> list[str]:
    """Names of the provider modules in the adapters package."""
    package = importlib.import_module(ADAPTERS_PACKAGE)
    names = []
    for module in pkgutil.iter_modules(package.__path__):
        name = module.name
        if name.startswith("_") or name in NON_ADAPTER_MODULES:
            continue
        names.append(name)
    return sorted(names)


def check() -> Report:
    """Run every check and return what was found."""
    problems: list[str] = []
    package = importlib.import_module(ADAPTERS_PACKAGE)
    from app.integrations.adapters import ALL_ADAPTERS, get_adapter
    from app.integrations.adapters.manifest import (
        APPROVAL_CLASSES,
        adapter_manifest,
        build_manifest,
        validate_manifest,
    )

    modules = _provider_modules()
    # 1. Every provider module imports and names its adapter after itself.
    for name in modules:
        try:
            module = importlib.import_module(f"{ADAPTERS_PACKAGE}.{name}")
        except Exception as error:  # noqa: BLE001 - a broken module is the finding
            problems.append(f"{name}: module does not import ({type(error).__name__})")
            continue
        adapter = getattr(module, "ADAPTER", None)
        if adapter is None:
            problems.append(f"{name}: module exposes no ADAPTER")
            continue
        if adapter.key != name:
            problems.append(f"{name}: ADAPTER.key is {adapter.key!r}, expected the module name")

    # 2. The registry matches the modules, one entry per adapter, no duplicates.
    keys = [adapter.key for adapter in ALL_ADAPTERS]
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    for key in duplicates:
        problems.append(f"registry: {key!r} is registered more than once")
    missing = sorted(set(modules) - set(keys))
    for key in missing:
        problems.append(f"registry: {key!r} has a module but is not in ALL_ADAPTERS")
    extra = sorted(set(keys) - set(modules))
    for key in extra:
        problems.append(f"registry: {key!r} is in ALL_ADAPTERS with no module")
    for key in keys:
        if get_adapter(key) is not ALL_ADAPTERS[keys.index(key)]:
            problems.append(f"registry: get_adapter({key!r}) does not return the registered adapter")

    # 3. Every registered adapter has a manifest that validates, and every tool
    #    in it carries a known approval class.
    seen_tools: dict[str, str] = {}
    for adapter in ALL_ADAPTERS:
        if adapter_manifest(adapter.key) is None:
            problems.append(f"{adapter.key}: no manifest declaration")
            continue
        try:
            manifest = build_manifest(adapter)
        except (KeyError, ValueError) as error:
            problems.append(f"{adapter.key}: manifest does not build ({error})")
            continue
        for problem in validate_manifest(manifest):
            problems.append(f"{adapter.key}: manifest {problem}")
        if manifest["approval_class"] not in APPROVAL_CLASSES:
            problems.append(f"{adapter.key}: unknown adapter approval class")

        # 4. Tool names are prefixed with the key, unique, and classified.
        for tool in manifest["tools"]:
            name = tool["name"]
            if not name.startswith(f"{adapter.key}_"):
                problems.append(f"{adapter.key}: tool {name!r} is not prefixed with the key")
            if tool["approval_class"] not in APPROVAL_CLASSES:
                problems.append(f"{adapter.key}: tool {name!r} has an unknown approval class")
            if name in seen_tools:
                problems.append(f"tool {name!r} is published by both {seen_tools[name]} and {adapter.key}")
            seen_tools[name] = adapter.key

    # 5. The package itself must expose the registry entry points the rest of
    #    the app imports.
    for attribute in ("ALL_ADAPTERS", "get_adapter"):
        if not hasattr(package, attribute):
            problems.append(f"package: {ADAPTERS_PACKAGE} exposes no {attribute}")

    return Report(problems=problems, adapters=sorted(keys), tools=len(seen_tools))


def main() -> int:
    report = check()
    print(f"adapters: {len(report.adapters)}, tools: {report.tools}")
    if report.ok:
        print("OK: every adapter imports, is registered, and has a valid manifest")
        return 0
    print(f"{len(report.problems)} problem(s):")
    for problem in report.problems:
        print(f"  - {problem}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
