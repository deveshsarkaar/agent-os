"""Smoke check for the Cashfree payment-link adapter.

    python scripts/check_cashfree.py

Prints SKIP when `CASHFREE_CLIENT_ID`/`CASHFREE_CLIENT_SECRET` are absent, and
otherwise confirms the adapter imports, is registered, and its manifest
validates. It makes no provider call on purpose: every Cashfree call that proves
the credential creates state, so the live proof is a deliberate
`cashfree_create_payment_link` run with a small amount.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _smoke import report  # noqa: E402


def main() -> int:
    report("cashfree")
    print("Done. No chargeable call was made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
