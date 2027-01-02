"""Read-only API smoke check for a running Agent OS instance.

Stdlib only, GET requests only, nothing is written or sent anywhere.
Checks liveness/readiness plus the demo-read endpoints, whose expected
status depends on how the instance is configured:

- ``--demo`` (DEMO_MODE on): demo reads answer 200 without a token
  (``/api/meetings/live`` may honestly 404 when no meeting is live).
- default (demo off, no token): demo reads must answer 401.
- ``--token-env NAME``: bearer token read from that environment
  variable (never pass a token on the command line); demo reads must
  answer 200, and the audit export must answer 200 too.

Usage:
    python scripts/api_smoke.py --base-url http://localhost:8000 --demo
    AGENTOS_TOKEN=... python scripts/api_smoke.py \
        --base-url https://example.internal --token-env AGENTOS_TOKEN

Exit status is 1 when any check fails.
"""
from __future__ import annotations

import argparse
import os
import sys
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional, Tuple

HEALTH_PATHS = ("/healthz", "/readyz", "/api/health")
DEMO_READ_PATHS = (
    "/api/leads",
    "/api/kpis",
    "/api/agents",
    "/api/bootstrap",
    "/api/company/overview",
    "/api/company/workforce",
    "/api/tenants/me",
    "/api/integrations",
    "/api/meetings/live",
    "/api/reports/digest",
)
# 404 is an honest answer here when nothing is live; 401 is not.
MAY_404_WHEN_OK = frozenset({"/api/meetings/live"})

# opener(url, headers) -> HTTP status code
Opener = Callable[[str, Dict[str, str]], int]
Check = Tuple[str, bool, str]


def _urllib_opener(url: str, headers: Dict[str, str]) -> int:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def run_checks(base_url: str, token: Optional[str] = None,
               demo: bool = False,
               opener: Opener = _urllib_opener) -> List[Check]:
    base = base_url.rstrip("/")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    checks: List[Check] = []

    def probe(path: str, allowed: Tuple[int, ...]) -> None:
        try:
            status = opener(base + path, dict(headers))
        except Exception as exc:  # noqa: BLE001 - report, never crash
            checks.append((path, False, "error: %s" % exc.__class__.__name__))
            return
        checks.append((path, status in allowed,
                       "HTTP %d (want %s)" % (
                           status, "/".join(str(code) for code in allowed))))

    for path in HEALTH_PATHS:
        probe(path, (200,))
    public = demo or bool(token)
    for path in DEMO_READ_PATHS:
        if not public:
            probe(path, (401,))
        elif path in MAY_404_WHEN_OK:
            probe(path, (200, 404))
        else:
            probe(path, (200,))
    if token:
        # Audit export is bearer-only (app/ops/routes.py); a token
        # smoke proves it answers for the caller's own tenant.
        probe("/api/ops/audit/export?limit=1", (200,))
    return checks


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--demo", action="store_true",
                        help="instance runs with DEMO_MODE on")
    parser.add_argument("--token-env", default="",
                        help="env var holding a bearer token")
    args = parser.parse_args(argv)
    token = os.getenv(args.token_env) if args.token_env else None
    if args.token_env and not token:
        print("FAIL %s is not set" % args.token_env)
        return 1
    checks = run_checks(args.base_url, token=token, demo=args.demo)
    failed = 0
    for path, ok, detail in checks:
        print("%s %s %s" % ("ok  " if ok else "FAIL", path, detail))
        failed += 0 if ok else 1
    print("summary: %d ok, %d failed" % (len(checks) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
