"""New code waits for the central schema it needs (fms_cloud/common/schema.py)."""

from __future__ import annotations

import pytest
from conftest import REPO

from fms_cloud.common import schema
from fms_cloud.fiscal.httpserver import _readyz_check


def test_required_migration_is_the_newest_in_db_migrations():
    newest = max(p.name for p in (REPO / "db" / "migrations").glob("*.sql"))
    assert schema.REQUIRED_MIGRATION == newest, f"db/migrations gained {newest}: set REQUIRED_MIGRATION in fms_cloud/common/schema.py to it"


@pytest.fixture
def behind(db, monkeypatch):
    """The database as it is before the migrate service has run the newest migration."""
    db.execute("DELETE FROM public.schema_migrations WHERE name = $1", [schema.REQUIRED_MIGRATION])
    monkeypatch.setattr(schema, "_ready", False)
    yield
    db.execute("INSERT INTO public.schema_migrations(name) VALUES ($1) ON CONFLICT DO NOTHING", [schema.REQUIRED_MIGRATION])
    monkeypatch.setattr(schema, "_ready", False)


def _apply(db):
    db.execute("INSERT INTO public.schema_migrations(name) VALUES ($1)", [schema.REQUIRED_MIGRATION])


@pytest.mark.parametrize("client", ["core_client", "ingest_client"])
def test_apis_are_not_ready_until_the_migration_is_applied(request, behind, db, client):
    c = request.getfixturevalue(client)
    r = c.get("/readyz")
    assert r.status_code == 503
    assert r.json()["error"] == {"code": "schema_behind", "message": f"waiting for database migration {schema.REQUIRED_MIGRATION}"}
    assert c.get("/healthz").status_code == 200  # alive all the while: not restarted, just not sent traffic

    _apply(db)
    assert c.get("/readyz").json() == {"status": "ready"}


def test_worker_is_not_ready_until_the_migration_is_applied(behind, db):
    with pytest.raises(RuntimeError, match="waiting for database migration"):
        _readyz_check("default")
    _apply(db)
    _readyz_check("default")


def test_worker_waits_for_the_migration_before_starting(behind, db):
    logged, sleeps = [], []

    def sleep(s):
        sleeps.append(s)
        if len(sleeps) == 3:  # the migrate service finishes while the worker waits
            _apply(db)

    schema.wait_for_schema(logged.append, interval_s=5, sleep=sleep)
    assert sleeps == [5, 5, 5]
    assert logged == [
        f"waiting for database migration {schema.REQUIRED_MIGRATION} (run the migrate service)",  # said once, not every 5 s
        f"database migration {schema.REQUIRED_MIGRATION} is applied: starting",
    ]


def test_a_database_never_migrated_is_not_ready(db, monkeypatch):
    monkeypatch.setattr(schema, "_ready", False)
    db.execute("ALTER TABLE public.schema_migrations RENAME TO schema_migrations_hidden")
    try:
        assert schema.schema_ready() is False
    finally:
        db.execute("ALTER TABLE public.schema_migrations_hidden RENAME TO schema_migrations")
        monkeypatch.setattr(schema, "_ready", False)
