"""Shared body for the per-connector smoke checks.

A smoke check answers one question without spending the tenant's money: is this
adapter importable, registered, declared in the manifest, and are its credential
variables set? It never prints a credential value - only variable names - and it
exits 0 on SKIP so a scheduled run does not fail on a connector the operator has
not connected yet.

Connectors whose provider offers a free read (an OAuth token exchange, a fetch by
id) take a `--live` flag; the script for that connector documents the call it
makes. Nothing here creates a chargeable object.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def report(key: str):
    """Print the static checks for one adapter and return it with its status."""
    from app.integrations.adapters import get_adapter
    from app.integrations.adapters.manifest import adapter_manifest, validate_manifest

    adapter = get_adapter(key)
    if adapter is None:
        print(f"FAIL: {key} is not registered in ALL_ADAPTERS")
        raise SystemExit(1)
    manifest = adapter_manifest(key)
    if manifest is None:
        print(f"FAIL: {key} has no manifest declaration")
        raise SystemExit(1)
    problems = validate_manifest(manifest)
    if problems:
        print(f"FAIL: {key} manifest: {problems[0]}")
        raise SystemExit(1)
    print(f"OK: {key} imports, is registered, and its manifest is valid "
          f"(approval class {manifest['approval_class']}, {len(manifest['tools'])} tool(s))")
    if not adapter.configured():
        names = ", ".join(adapter.auth)
        print(f"SKIP: {key} is not configured (set {names})")
        return adapter, False
    print(f"OK: {key} credentials are present ({', '.join(adapter.auth)})")
    return adapter, True
