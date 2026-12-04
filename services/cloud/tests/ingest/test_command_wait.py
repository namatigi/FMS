"""GET /ingest/v1/edge/commands?wait=N: a gateway's long poll for commands (commandwait.py, migration 020)."""

from __future__ import annotations

import threading
import time

import pytest

from fms_cloud.ingest.commandwait import CommandWaiters, wait_for_commands

from .ingest_helpers import Fixture, create_fixture_station, edge_headers

URL = "/ingest/v1/edge/commands"


@pytest.fixture
def f(db) -> Fixture:
    return create_fixture_station(db, "edge")


def _queue(db, f: Fixture, cmd_id: str) -> None:
    db.execute(
        """INSERT INTO fms.edge_commands (id, station_id, type, command)
           VALUES ($1, $2, 'reload_config', jsonb_build_object('id', $1::text, 'type', 'reload_config'))""",
        [cmd_id, f.stationId],
    )


def _poll(client, f: Fixture, wait: float | str = 0, headers: dict[str, str] | None = None):
    return client.get(URL, {"wait": wait}, headers=headers if headers is not None else edge_headers(f))


def test_pending_commands_are_returned_at_once_and_only_once(ingest_client, db, f):
    _queue(db, f, "cmd-now")
    t0 = time.monotonic()
    r = _poll(ingest_client, f, wait=10)
    assert r.status_code == 200, r.content
    assert [c["id"] for c in r.json()["commands"]] == ["cmd-now"]
    assert time.monotonic() - t0 < 2, "a command already queued does not wait"
    row = db.one("SELECT status, delivered_via FROM fms.edge_commands WHERE id = 'cmd-now'")
    assert row == {"status": "delivered", "delivered_via": f.gw}
    assert _poll(ingest_client, f).json() == {"commands": []}, "not delivered again before the redelivery window"


def test_a_waiting_poll_answers_as_soon_as_a_command_is_queued(ingest_client, db, f, ingest_app):
    ingest_app.command_waiters.start()
    deadline = time.monotonic() + 5
    while not ingest_app.command_waiters.listening and time.monotonic() < deadline:
        time.sleep(0.05)
    assert ingest_app.command_waiters.listening, "the LISTEN connection is up"

    out: dict = {}

    def poll() -> None:
        from django.db import connections

        try:
            t0 = time.monotonic()
            out["r"] = _poll(ingest_client, f, wait=20)
            out["s"] = time.monotonic() - t0
        finally:
            connections.close_all()

    th = threading.Thread(target=poll)
    th.start()
    deadline = time.monotonic() + 15  # generous: a loaded machine (all CI jobs at once) is slow to start it
    while ingest_app.command_waiters.waiting == 0 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ingest_app.command_waiters.waiting == 1, "the request is waiting"
    _queue(db, f, "cmd-woken")
    th.join(25)
    assert not th.is_alive()
    assert [c["id"] for c in out["r"].json()["commands"]] == ["cmd-woken"]
    # woken by the command, not by the 20 s wait running out (slack for a loaded machine)
    assert out["s"] < 15, f"answered when the command was queued, not after the 20 s wait ({out['s']:.1f} s)"
    assert ingest_app.command_waiters.waiting == 0


def test_wait_is_capped(ingest_client, f, configure_ingest):
    configure_ingest(rate_limit_rps=0, command_wait_max_s=1)
    t0 = time.monotonic()
    r = _poll(ingest_client, f, wait=60)
    assert r.status_code == 200 and r.json() == {"commands": []}
    assert time.monotonic() - t0 < 5, "COMMAND_WAIT_MAX_S caps the wait"


def test_auth_method_and_bad_wait(ingest_client, f):
    assert _poll(ingest_client, f, headers={}).status_code == 401
    assert _poll(ingest_client, f, headers={**edge_headers(f), "authorization": "Bearer wrong"}).status_code == 401
    assert ingest_client.post(URL, headers=edge_headers(f)).status_code == 404
    r = _poll(ingest_client, f, wait="soon")
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_wait"


def test_no_free_waiting_slot_answers_at_once_with_a_retry_hint():
    waiters = CommandWaiters(max_waiters=1)
    assert waiters.enter()
    t0 = time.monotonic()
    res = wait_for_commands(waiters, "s1", list, 20)
    assert res == {"commands": [], "retry_after_s": 30}
    assert time.monotonic() - t0 < 1
    waiters.leave()


def test_waiters_wake_only_for_their_station():
    waiters = CommandWaiters(max_waiters=4)
    waiters.listening = True
    seen = waiters.version("s1")
    threading.Timer(0.2, waiters.notify, ["s2"]).start()
    threading.Timer(0.4, waiters.notify, ["s1"]).start()
    t0 = time.monotonic()
    assert waiters.wait("s1", seen, 5)
    assert 0.3 < time.monotonic() - t0 < 2, "woken by s1, not by s2"


def test_without_the_listener_a_waiting_poll_looks_again_every_few_seconds():
    waiters = CommandWaiters(max_waiters=4)  # never started: no LISTEN connection
    calls = []

    def take():
        calls.append(time.monotonic())
        return [{"id": "late"}] if len(calls) >= 3 else []

    res = wait_for_commands(waiters, "s1", take, 20)
    assert res == {"commands": [{"id": "late"}]}
    assert calls[-1] - calls[0] < 10, "looked again after ~3 s instead of waiting the full 20 s"
