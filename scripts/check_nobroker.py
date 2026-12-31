"""Live smoke check for the NoBroker adapter (ticket T6).

Run ``python scripts/check_nobroker.py``. The behaviour and the skip rules
live in scripts/check_common.py; this file only names the adapter.
"""

import check_common

if __name__ == "__main__":
    raise SystemExit(check_common.main("nobroker"))
