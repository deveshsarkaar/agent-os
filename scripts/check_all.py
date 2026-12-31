"""Run every adapter smoke check and print a coverage summary (ticket T6).

Exit status is 1 when any check failed; a skipped check is not a failure. The
coverage line says how many adapters are checked with a read-only call, how many
parse locally, and how many are write-gated until CHECK_ALLOW_WRITE=1 is set,
so a quiet run still shows what the set actually covers.
"""

import collections

import check_common


def coverage() -> str:
    modes = collections.Counter(spec.mode for spec in check_common.SPECS.values())
    return (
        f"coverage: {len(check_common.SPECS)} adapters - "
        f"{modes[check_common.READ]} read, {modes[check_common.LOCAL]} local, "
        f"{modes[check_common.WRITE]} write-gated"
    )


def main() -> int:
    counts = {"ok": 0, "skip": 0, "fail": 0}
    for key in check_common.adapter_keys():
        status, line = check_common.run(key)
        counts[status] += 1
        print(line)
    print(coverage())
    print(f"summary: {counts['ok']} ok, {counts['skip']} skipped, {counts['fail']} failed")
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
