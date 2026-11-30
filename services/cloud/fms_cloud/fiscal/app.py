"""Wiring of the worker (services/fiscal-worker/src/app.ts)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from fms_cloud.common.db import primary

from .config import WorkerConfig
from .core import Log, permanent
from .handlers import ALL_HANDLERS
from .handlers.base import JobHandler, WorkerDeps
from .jscompat import coalesce
from .metrics import Metrics, create_metrics
from .notifiers import notifiers_from_config
from .printer import create_printer
from .queue import JobQueue
from .scheduler import Scheduler, SchedulerDeps
from .storage import LocalDirStorage
from .worker import Worker
from .zra import ZraVsdcClient


def fiscal_client_factory(cfg: WorkerConfig, http: httpx.Client | None = None, db: Any | None = None) -> Callable[..., ZraVsdcClient]:
    """VSDC client per seller TPIN + branch (and station).

    The device comes from, in order: the station's row in fms.station_vsdc (read on every call, so
    a change applies without a restart), ZRA_VSDC_DEVICES["<tpin>:<bhfId>"], then ZRA_VSDC_URL /
    ZRA_DEVICE_SERIAL. Clients are cached per distinct device setting.
    """
    cache: dict[tuple[Any, ...], ZraVsdcClient] = {}
    lock = threading.Lock()

    def get(tpin: str, bhf_id: str, station_id: str | None = None) -> ZraVsdcClient:
        key = f"{tpin}:{bhf_id}"
        row = (
            db.one("SELECT base_url, device_serial, cmc_key FROM fms.station_vsdc WHERE station_id = $1::uuid", [station_id])
            if db is not None and station_id
            else None
        )
        if row:
            base_url, serial, cmc_key = row["base_url"], row["device_serial"], row["cmc_key"]
        else:
            dev = cfg.zra.devices.get(key) or {}
            base_url = coalesce(dev.get("baseUrl"), cfg.zra.default_base_url)
            serial = dev.get("deviceSerial") if dev.get("deviceSerial") is not None else cfg.zra.default_device_serial
            cmc_key = dev.get("cmcKey")
        if not base_url:
            raise permanent(f"No VSDC configured for {key} (set the station's fiscal device, ZRA_VSDC_URL or ZRA_VSDC_DEVICES)", "NO_VSDC")
        ck = (key, base_url, serial, cmc_key)
        with lock:
            c = cache.get(ck)
            if c is None:
                c = ZraVsdcClient(
                    base_url=base_url,
                    tpin=tpin,
                    bhf_id=bhf_id,
                    device_serial=serial,
                    cmc_key=cmc_key,
                    timeout_ms=cfg.zra.timeout_ms,
                    vat_rates=cfg.zra.vat_rates,
                    http=http,
                )
                cache[ck] = c
            return c

    return get


@dataclass
class App:
    deps: WorkerDeps
    worker: Worker
    scheduler: Scheduler


def _forget_push_tokens(db: Any) -> Callable[[list[str]], None]:
    """Push tokens the push service no longer knows (app removed): stop sending to them."""
    return lambda tokens: db.execute("DELETE FROM fms.user_devices WHERE token = ANY($1::text[])", [tokens])


def create_app(
    config: WorkerConfig,
    log: Log,
    *,
    queue: JobQueue | None = None,
    metrics: Metrics | None = None,
    http: httpx.Client | None = None,
    fiscal_client_for: Callable[[str, str], Any] | None = None,
    notifiers: list[Any] | None = None,
    storage: Any | None = None,
    receipt_archive: Any | None = None,
    handlers: list[JobHandler] | None = None,
) -> App:
    """Overrides mirror the TypeScript `overrides` (tests). The database is Django's default connection."""
    db = primary
    queue = queue or JobQueue(db, backoff_base_ms=config.backoff_base_ms, backoff_max_ms=config.backoff_max_ms)
    metrics = metrics or create_metrics(queue.depth)
    http = http or httpx.Client()
    if receipt_archive is None and config.zra.receipt_archive_dir:
        receipt_archive = create_printer({"driver": "file", "dir": config.zra.receipt_archive_dir})
    deps = WorkerDeps(
        db=db,
        queue=queue,
        config=config,
        log=log,
        metrics=metrics,
        fiscal_client_for=fiscal_client_for or fiscal_client_factory(config, db=db),
        notifiers=notifiers if notifiers is not None else notifiers_from_config(config, log, http, forget_tokens=_forget_push_tokens(db)),
        storage=storage or LocalDirStorage(config.export_dir),
        receipt_archive=receipt_archive,
        http=http,
    )
    worker = Worker(deps, handlers if handlers is not None else ALL_HANDLERS)
    scheduler = Scheduler(SchedulerDeps(db=db, queue=queue, config=config, log=log, metrics=metrics))
    return App(deps=deps, worker=worker, scheduler=scheduler)
