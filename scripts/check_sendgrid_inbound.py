"""Live smoke check for the Sendgrid Inbound adapter (ticket T6).

Run ``python scripts/check_sendgrid_inbound.py``. The behaviour and the skip rules
live in scripts/check_common.py; this file only names the adapter.
"""

import check_common

if __name__ == "__main__":
    raise SystemExit(check_common.main("sendgrid_inbound"))
