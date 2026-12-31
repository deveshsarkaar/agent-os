"""Run every adapter smoke check and print a one-line summary (ticket T6).

Exit status is 1 when any check failed; a skipped check is not a failure.
"""

import check_common


def main() -> int:
    counts = {"ok": 0, "skip": 0, "fail": 0}
    for key in check_common.adapter_keys():
        status, line = check_common.run(key)
        counts[status] += 1
        print(line)
    print(f"summary: {counts['ok']} ok, {counts['skip']} skipped, {counts['fail']} failed")
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
