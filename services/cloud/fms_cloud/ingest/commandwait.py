"""Long poll for edge commands: GET /ingest/v1/edge/commands?wait=N.

A gateway keeps one of these requests open, so a command (a price change, a reprint) reaches the
station within a second or two instead of riding on the reply to its next upload. Commands are
still piggy-backed on batch replies too; both paths take them with take_edge_commands, so a command
is delivered once either way.

Waking up: an AFTER INSERT trigger on fms.edge_commands sends NOTIFY fms_edge_commands with the
station id (db/migrations/020). One thread per process LISTENs on its own connection and wakes the
requests waiting for that station. Without the listener (it reconnects in the background), waiting
requests look again every few seconds.

Threads: gunicorn gthread workers give each request a thread, so a waiting request holds one. At most
COMMAND_WAIT_MAX_WAITERS requests wait per process (half the threads by default); past that the
request answers at once with retry_after_s and the gateway falls back to the batch replies. A waiting
request gives its database connection back while it waits.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from django.db import connections

log = logging.getLogger(__name__)

CHANNEL = "fms_edge_commands"
_POLL_WITHOUT_LISTENER_S = 3.0


class CommandWaiters:
    def __init__(self, max_waiters: int, connect: Callable[[], Any] | None = None) -> None:
        self.max_waiters = max_waiters
        self._connect = connect
        self._cond = threading.Condition()
        self._versions: dict[str, int] = {}
        self._waiting = 0
        self._started = False
        self._stop = threading.Event()
        self.listening = False

    # ---------------------------------------------------------------- waiting

    def version(self, station_id: str) -> int:
        with self._cond:
            return self._versions.get(station_id, 0)

    def notify(self, station_id: str) -> None:
        with self._cond:
            self._versions[station_id] = self._versions.get(station_id, 0) + 1
            if len(self._versions) > 100_000:
                self._versions = {station_id: self._versions[station_id]}
            self._cond.notify_all()

    def enter(self) -> bool:
        """Take a waiting slot; False when this process already has max_waiters waiting."""
        with self._cond:
            if self._waiting >= self.max_waiters:
                return False
            self._waiting += 1
            return True

    def leave(self) -> None:
        with self._cond:
            self._waiting -= 1

    @property
    def waiting(self) -> int:
        with self._cond:
            return self._waiting

    def wait(self, station_id: str, seen: int, timeout: float) -> bool:
        """Block until the station's version moves past `seen` or the timeout. True when notified."""
        if not self.listening:
            timeout = min(timeout, _POLL_WITHOUT_LISTENER_S)
        with self._cond:
            return self._cond.wait_for(lambda: self._versions.get(station_id, 0) != seen, timeout)

    # ---------------------------------------------------------------- LISTEN

    def start(self) -> None:
        with self._cond:
            if self._started or self._connect is None:
                return
            self._started = True
        threading.Thread(target=self._listen_forever, name="edge-command-listener", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _listen_forever(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                with self._connect() as conn:
                    conn.execute(f"LISTEN {CHANNEL}")
                    self.listening = True
                    backoff = 1.0
                    # Wake everyone once: a command queued while the listener was down was missed.
                    self._wake_all()
                    while not self._stop.is_set():
                        for n in conn.notifies(timeout=5):
                            self.notify(n.payload)
            except Exception as e:  # noqa: BLE001 - keep listening; waiters poll meanwhile
                if self.listening:
                    log.warning("edge command listener lost its connection: %s", e)
            finally:
                self.listening = False
            self._stop.wait(backoff)
            backoff = min(30.0, backoff * 2)

    def _wake_all(self) -> None:
        with self._cond:
            for k in list(self._versions):
                self._versions[k] += 1
            self._cond.notify_all()


def listen_connection() -> Any:
    """A psycopg connection to the primary, outside Django's per-thread connections, for LISTEN."""
    import psycopg

    params = connections["default"].get_connection_params()
    params.pop("cursor_factory", None)
    params.pop("context", None)
    params.pop("prepare_threshold", None)
    return psycopg.connect(**params, autocommit=True)


def wait_for_commands(
    waiters: CommandWaiters,
    station_id: str,
    take: Callable[[], list[dict[str, Any]]],
    wait_s: float,
) -> dict[str, Any]:
    """-> {"commands": [...]} as soon as the station has commands, or empty after wait_s.
    {"commands": [], "retry_after_s": n} when this process has no waiting slot free."""
    commands = take()
    if commands or wait_s <= 0:
        return {"commands": commands}
    if not waiters.enter():
        return {"commands": [], "retry_after_s": 30}
    try:
        deadline = time.monotonic() + wait_s
        while True:
            seen = waiters.version(station_id)
            commands = take()
            left = deadline - time.monotonic()
            if commands or left <= 0:
                return {"commands": commands}
            # Give the thread's database connection back while waiting (persistent connections
            # would otherwise hold one Postgres backend per waiting gateway).
            connections["default"].close()
            waiters.wait(station_id, seen, left)
    finally:
        waiters.leave()
