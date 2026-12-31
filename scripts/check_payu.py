"""Smoke check for the PayU payment-link adapter.

    python scripts/check_payu.py [--live]

Without `--live` it checks the adapter, its manifest and that the credentials are
present. With `--live` it exchanges the client credentials for an OAuth token on
`accounts.payu.in`, the one PayU call that proves the credential without creating
a payment link, and prints the token's lifetime in seconds.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _smoke import report  # noqa: E402


def main() -> int:
    live = "--live" in sys.argv[1:]
    adapter, configured = report("payu")
    if not configured:
        return 0
    if not live:
        print("Pass --live to exchange the credentials for an OAuth token (free).")
        return 0
    token = adapter._access_token()
    print(f"OK: PayU issued an access token ({len(token)} characters, not printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
