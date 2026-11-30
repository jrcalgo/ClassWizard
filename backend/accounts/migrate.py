"""Prepare accounts storage at boot: create the key file and the schema.

    python -m backend.accounts.migrate

Waits up to 60 s for the accounts database. A failure is reported but does not
stop the API: the app then runs anonymous-only (GET /config accounts_enabled).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import psycopg

from backend.accounts import db
from backend.accounts.keys import key_dir, load_keys

SCHEMA = Path(__file__).with_name("schema.sql")


def main() -> int:
    try:
        load_keys()
        print(f"account keys ready in {key_dir()}")
    except Exception as exc:
        print(f"account keys unavailable: {exc!r}", file=sys.stderr)
        return 1
    last = None
    for _ in range(60):
        try:
            with psycopg.connect(db.url(), autocommit=True, connect_timeout=3) as conn:
                conn.execute(SCHEMA.read_text())
            print("accounts database schema ready")
            return 0
        except (psycopg.OperationalError, KeyError) as exc:
            last = exc
            time.sleep(1)
    print(f"accounts database unavailable: {last!r}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
