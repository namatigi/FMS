"""Opening meter readings (totalisers) per nozzle (018_nozzle_baselines.sql).

At commissioning, or when a pump's meter is replaced or reset, the engineer records what each
nozzle's volume totaliser shows. Ingest compares a nozzle's next sale with that reading, so fuel
dispensed before the first recorded sale is caught as a TotalizerMismatch, like any later gap.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Any

from django.http import HttpRequest
from ninja import Router, Schema
from pydantic import Field

from ...common.db import primary, tx
from ...common.errors import bad_request
from ..audit import audit
from ..auth import require_roles, require_user
from ..scope import assert_station_in_scope

router = Router(tags=["stations"])

_WRITERS = ("platform_admin", "owner", "manager")


class Reading(Schema):
    pump_no: Annotated[int, Field(ge=1, le=99)]
    nozzle_no: Annotated[int, Field(ge=1, le=9)]
    total_volume_l: Annotated[float, Field(ge=0, le=1e12)]
    total_amount: Annotated[float, Field(ge=0, le=1e14)] | None = None
    # When the meter was read (default: now). Sales after this time are compared with it.
    read_at: dt.datetime | None = None
    note: Annotated[str, Field(max_length=500)] | None = None


class ReadingsIn(Schema):
    readings: Annotated[list[Reading], Field(min_length=1, max_length=200)]


def _list(c: Any, station_id: str) -> list[dict[str, Any]]:
    return c.query(
        """SELECT n.pump_no, n.nozzle_no, b.total_volume_l, b.total_amount, b.read_at, b.note, b.recorded_at,
                  u.full_name AS recorded_by_name
             FROM fms.nozzles n
             LEFT JOIN fms.nozzle_baselines b ON b.station_id = n.station_id AND b.pump_no = n.pump_no AND b.nozzle_no = n.nozzle_no
             LEFT JOIN fms.users u ON u.id = b.recorded_by
            WHERE n.station_id = $1
            ORDER BY n.pump_no, n.nozzle_no""",
        [station_id],
    )


@router.get("/stations/{id}/nozzle-baselines", summary="Each configured nozzle's opening meter reading (null when not recorded)")
def list_baselines(request: HttpRequest, id: str):
    pr = require_user(request)
    assert_station_in_scope(primary, pr, id)
    return _list(primary, id)


@router.put("/stations/{id}/nozzle-baselines", summary="Record opening meter readings (commissioning, or a replaced / reset meter)")
def put_baselines(request: HttpRequest, id: str, body: ReadingsIn):
    pr = require_user(request)
    require_roles(request, *_WRITERS)
    assert_station_in_scope(primary, pr, id)
    keys = [(r.pump_no, r.nozzle_no) for r in body.readings]
    if len(set(keys)) != len(keys):
        raise bad_request("each pump and nozzle may appear once")
    now = dt.datetime.now(dt.UTC)
    if any(r.read_at and r.read_at > now + dt.timedelta(minutes=5) for r in body.readings):
        raise bad_request("read_at is in the future")
    with tx() as c:
        known = {(n["pump_no"], n["nozzle_no"]) for n in c.query("SELECT pump_no, nozzle_no FROM fms.nozzles WHERE station_id = $1", [id])}
        unknown = [f"{p}/{n}" for p, n in keys if (p, n) not in known]
        if unknown:
            raise bad_request(f"not a configured nozzle at this station (pump/nozzle): {', '.join(unknown)}", "unknown_nozzle")
        for r in body.readings:
            c.execute(
                """INSERT INTO fms.nozzle_baselines (station_id, pump_no, nozzle_no, total_volume_l, total_amount, read_at, recorded_by, note)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                   ON CONFLICT (station_id, pump_no, nozzle_no) DO UPDATE SET total_volume_l = EXCLUDED.total_volume_l,
                       total_amount = EXCLUDED.total_amount, read_at = EXCLUDED.read_at, recorded_by = EXCLUDED.recorded_by,
                       recorded_at = now(), note = EXCLUDED.note""",
                [id, r.pump_no, r.nozzle_no, r.total_volume_l, r.total_amount, r.read_at or now, pr.id, r.note],
            )
        audit(
            c,
            request,
            "station.nozzle_baselines_set",
            entity="station",
            entity_id=id,
            details={
                "readings": [{"pump_no": r.pump_no, "nozzle_no": r.nozzle_no, "total_volume_l": r.total_volume_l} for r in body.readings]
            },
        )
        return _list(c, id)
