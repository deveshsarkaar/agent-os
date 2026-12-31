"""Smoke check for the Digio eSign adapter.

    python scripts/check_digio.py

Prints SKIP when `DIGIO_CLIENT_ID`/`DIGIO_CLIENT_SECRET` are absent, and
otherwise confirms the adapter imports, is registered, and its manifest
validates. No provider call is made: creating an eSign request is metered per
document, so the live proof is a deliberate `digio_create_esign_request` run on a
sandbox document.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _smoke import report  # noqa: E402


def main() -> int:
    report("digio")
    print("Done. No metered call was made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
