"""Whether the central schema (db/migrations, applied by the migrate service) is new enough for this code.

The migrate service and these services can be deployed at the same time (Railway redeploys every
service whose files changed, in no particular order). Until the migration this code needs is
recorded in public.schema_migrations, core-api and ingest-api report not ready on /readyz, so the
platform keeps the previous version serving, and the worker claims no jobs.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from django.db import connections

from .db import Conn

# The newest file in db/migrations. Update it with every new migration (tests/test_schema.py fails
# until you do).
REQUIRED_MIGRATION = "022_alert_resolution_perf.sql"

_ready = False  # once the migration is there it stays there: stop asking


def schema_ready(alias: str = "default") -> bool:
    """True once REQUIRED_MIGRATION is applied. Raises if the database can't be asked."""
    global _ready
    if not _ready:
        db = Conn(alias)
        # Two queries: Postgres resolves every table in a statement before running it, so one
        # statement naming schema_migrations fails outright on a database never migrated.
        if not db.scalar("SELECT to_regclass('public.schema_migrations') IS NOT NULL"):
            return False
        _ready = bool(db.scalar("SELECT EXISTS (SELECT 1 FROM public.schema_migrations WHERE name = $1)", [REQUIRED_MIGRATION]))
    return _ready


def wait_for_schema(log: Callable[[str], None], interval_s: float = 5.0, sleep: Callable[[float], None] = time.sleep) -> None:
    """Block until schema_ready(), logging once while waiting (and again if the check itself fails)."""
    said = None
    while True:
        try:
            if schema_ready():
                if said:
                    log(f"database migration {REQUIRED_MIGRATION} is applied: starting")
                return
            msg = f"waiting for database migration {REQUIRED_MIGRATION} (run the migrate service)"
        except Exception as err:  # noqa: BLE001
            msg = f"can't check the database migrations yet: {err}"
            connections["default"].close_if_unusable_or_obsolete()  # reconnect on the next try
        if msg != said:
            log(msg)
            said = msg
        sleep(interval_s)
