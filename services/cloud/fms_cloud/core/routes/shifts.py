"""Station shifts: open and close with nozzle totaliser readings (station operators).

A shift records every nozzle's electronic totalisers when it opens and when it closes.
Readings are taken automatically from each nozzle's latest sale (PTS-2 reports the
totalisers with every sale) unless the operator enters what the pump display shows.
At close the summary compares, per nozzle:

  meter litres     = closing - opening volume totaliser
  recorded litres  = sum of pump_transactions in the shift window

A positive difference is fuel that left the nozzle without a recorded sale (manual mode,
the theft pattern TotalizerMismatch also flags). Sales amount vs cash declared gives the
cash difference; payment types are not recorded yet, so every sale counts as cash.

Closing needs the operator's approval: their own password (checked here, with the same
failure lockout as sign-in) or biometrics (checked on the device; recorded in the audit log).
"""

from __future__ import annotations

from typing import Any, Literal

from django.http import HttpRequest
from ninja import Query, Router, Schema
from pydantic import Field

from ...common.crypto import verify_password
from ...common.db import Conn, primary, ro, tx
from ...common.errors import HttpError, not_found
from ...common.sqlutil import Params, round_
from ..audit import audit
from ..auth import client_ip, require_user
from ..scope import assert_station_in_scope, station_id_scope
from .auth import LOCK_WINDOW_MIN, MAX_FAILURES
from .stations import CoerceInt, JsonInt, JsonNum, path_int, station_pumps

router = Router(tags=["shifts"])

SHIFT_ROLES = ("platform_admin", "owner", "manager", "operator")


class Reading(Schema):
    pump_no: JsonInt = Field(..., ge=1, le=99)
    nozzle_no: JsonInt = Field(..., ge=1, le=9)
    total_volume_l: JsonNum = Field(..., ge=0, le=1e12)
    total_amount: JsonNum | None = Field(None, ge=0, le=1e14)


class OpenBody(Schema):
    readings: list[Reading] | None = Field(None, max_length=200)
    notes: str | None = Field(None, max_length=2000)


class Approval(Schema):
    """How the operator approved closing: their password, or biometrics on the device."""

    method: Literal["password", "biometric"]
    password: str | None = Field(None, max_length=200)


class CloseBody(Schema):
    approval: Approval
    readings: list[Reading] | None = Field(None, max_length=200)
    cash_declared: JsonNum | None = Field(None, ge=0, le=1e12)
    notes: str | None = Field(None, max_length=2000)


class ShiftsQuery(Schema):
    limit: CoerceInt = Field(20, ge=1, le=100)


def _take_readings(c: Conn, shift_id: int, station_id: str, kind: str, manual: list[Reading] | None) -> None:
    """Store one reading per nozzle: the operator's value where given, else the latest-sale totaliser."""
    by_key = {(r.pump_no, r.nozzle_no): r for r in (manual or [])}
    seen: set[tuple[int, int]] = set()
    for p in station_pumps(c, station_id):
        for n in p["nozzles"]:
            key = (p["pump_no"], n["nozzle_no"])
            seen.add(key)
            m = by_key.get(key)
            vol = m.total_volume_l if m else n["total_volume_l"]
            amt = m.total_amount if m else n["total_amount"]
            c.execute(
                """INSERT INTO fms.shift_readings (shift_id, kind, pump_no, nozzle_no, product_code, total_volume_l, total_amount, source)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
                [shift_id, kind, key[0], key[1], n["product_code"], vol, amt, "manual" if m else "auto"],
            )
    for key, m in by_key.items():  # a nozzle the operator read that has never sold
        if key not in seen:
            c.execute(
                """INSERT INTO fms.shift_readings (shift_id, kind, pump_no, nozzle_no, total_volume_l, total_amount, source)
                   VALUES ($1, $2, $3, $4, $5, $6, 'manual')""",
                [shift_id, kind, key[0], key[1], m.total_volume_l, m.total_amount],
            )


def _user_ref(u_id: str | None, name: str | None) -> dict[str, Any] | None:
    return {"id": u_id, "name": name} if u_id else None


def shift_detail(db: Conn, shift_id: int) -> dict[str, Any] | None:
    s = db.one(
        """SELECT s.id, s.station_id, s.status, s.opened_at, s.opened_by, ou.full_name AS opened_by_name,
                  s.closed_at, s.closed_by, cu.full_name AS closed_by_name, s.cash_declared, s.notes
             FROM fms.shifts s
             LEFT JOIN fms.users ou ON ou.id = s.opened_by
             LEFT JOIN fms.users cu ON cu.id = s.closed_by
            WHERE s.id = $1""",
        [shift_id],
    )
    if not s:
        return None
    readings = db.query(
        """SELECT kind, pump_no, nozzle_no, product_code, total_volume_l, total_amount, source
             FROM fms.shift_readings WHERE shift_id = $1 ORDER BY kind DESC, pump_no, nozzle_no""",
        [shift_id],
    )
    opening = {(r["pump_no"], r["nozzle_no"]): r for r in readings if r["kind"] == "open"}
    closing = {(r["pump_no"], r["nozzle_no"]): r for r in readings if r["kind"] == "close"}
    # Recorded sales in the shift window (up to now while the shift is open).
    sales = db.query(
        f"""SELECT pump_no, nozzle_no, max(product_code) AS product_code, count(*) AS tx_count,
                   coalesce(sum(volume_l), 0) AS volume_l, coalesce(sum(amount), 0) AS amount
              FROM fms.pump_transactions
             WHERE station_id = $1 AND ended_at > $2 AND ended_at <= {"$3" if s["closed_at"] else "now()"}
             GROUP BY pump_no, nozzle_no""",
        [s["station_id"], s["opened_at"]] + ([s["closed_at"]] if s["closed_at"] else []),
    )
    by_sale = {(r["pump_no"], r["nozzle_no"]): r for r in sales}
    current: dict[tuple[int, int], dict[str, Any]] = {}
    if s["status"] == "open":  # live meter so far: latest totalisers
        for p in station_pumps(db, s["station_id"]):
            for n in p["nozzles"]:
                current[(p["pump_no"], n["nozzle_no"])] = n

    nozzles = []
    tot = {"meter_volume_l": 0.0, "recorded_volume_l": 0.0, "recorded_amount": 0.0, "tx_count": 0, "unrecorded_l": 0.0}
    for key in sorted(set(opening) | set(closing) | set(by_sale)):
        o, cl, sale = opening.get(key), closing.get(key), by_sale.get(key)
        end = cl["total_volume_l"] if cl else (current.get(key) or {}).get("total_volume_l")
        meter = round_(end - o["total_volume_l"]) if (o and o["total_volume_l"] is not None and end is not None) else None
        rec_v = round_(sale["volume_l"]) if sale else 0
        rec_a = round_(sale["amount"], 2) if sale else 0
        txc = sale["tx_count"] if sale else 0
        unrec = round_(meter - rec_v) if meter is not None else None
        nozzles.append(
            {
                "pump_no": key[0],
                "nozzle_no": key[1],
                "product_code": (o or cl or sale or {}).get("product_code"),
                "meter_volume_l": meter,
                "recorded_volume_l": rec_v,
                "recorded_amount": rec_a,
                "tx_count": txc,
                "unrecorded_l": unrec,
            }
        )
        tot["meter_volume_l"] += meter or 0
        tot["recorded_volume_l"] += rec_v
        tot["recorded_amount"] += rec_a
        tot["tx_count"] += txc
        tot["unrecorded_l"] += unrec or 0
    totals = {k: (v if k == "tx_count" else round_(v, 2 if k == "recorded_amount" else 3)) for k, v in tot.items()}
    cash_diff = round_(s["cash_declared"] - totals["recorded_amount"], 2) if s["cash_declared"] is not None else None

    def strip(r: dict[str, Any]) -> dict[str, Any]:
        return {k: r[k] for k in ("pump_no", "nozzle_no", "product_code", "total_volume_l", "total_amount", "source")}

    return {
        "id": s["id"],
        "station_id": s["station_id"],
        "status": s["status"],
        "opened_at": s["opened_at"],
        "opened_by": _user_ref(s["opened_by"], s["opened_by_name"]),
        "closed_at": s["closed_at"],
        "closed_by": _user_ref(s["closed_by"], s["closed_by_name"]),
        "cash_declared": s["cash_declared"],
        "notes": s["notes"],
        "readings": {"open": [strip(r) for r in opening.values()], "close": [strip(r) for r in closing.values()]},
        "summary": {"nozzles": nozzles, "totals": totals, "cash_difference": cash_diff},
    }


def _shift_in_scope(db: Conn, request: HttpRequest, shift_id: int) -> dict[str, Any]:
    pr = require_user(request)
    p = Params([shift_id])
    row = db.one(f"SELECT id, station_id, status FROM fms.shifts WHERE id = $1 AND {station_id_scope(pr, p)}", p.values)
    if not row:
        raise not_found("shift")
    return row


@router.get("/stations/{id}/shifts", summary="Shifts of a station, newest first (array)")
def list_shifts(request: HttpRequest, id: str, q: Query[ShiftsQuery]):
    pr = require_user(request)
    db = ro()
    assert_station_in_scope(db, pr, id)
    rows = db.query(
        """SELECT s.id, s.status, s.opened_at, ou.full_name AS opened_by_name, s.closed_at, cu.full_name AS closed_by_name,
                  s.cash_declared
             FROM fms.shifts s
             LEFT JOIN fms.users ou ON ou.id = s.opened_by
             LEFT JOIN fms.users cu ON cu.id = s.closed_by
            WHERE s.station_id = $1 ORDER BY s.opened_at DESC LIMIT $2""",
        [id, q.limit],
    )
    return rows


@router.get("/stations/{id}/shifts/current", summary="The open shift with its running summary, or {shift: null}")
def current_shift(request: HttpRequest, id: str):
    pr = require_user(request)
    db = ro()
    assert_station_in_scope(db, pr, id)
    sid = db.scalar("SELECT id FROM fms.shifts WHERE station_id = $1 AND status = 'open'", [id])
    return {"shift": shift_detail(db, sid) if sid else None}


@router.post("/stations/{id}/shifts", response={201: dict}, summary="Open a shift (records opening totalisers)")
def open_shift(request: HttpRequest, id: str, body: OpenBody):
    pr = require_user(request, SHIFT_ROLES)
    with tx() as c:
        assert_station_in_scope(c, pr, id)
        if c.scalar("SELECT 1 FROM fms.shifts WHERE station_id = $1 AND status = 'open'", [id]):
            raise HttpError(409, "shift_already_open", "a shift is already open at this station")
        sid = c.scalar(
            "INSERT INTO fms.shifts (station_id, opened_by, notes) VALUES ($1, $2, $3) RETURNING id",
            [id, pr.id, body.notes],
        )
        _take_readings(c, sid, id, "open", body.readings)
        audit(
            c, request, "shift.open", entity="shift", entity_id=sid, details={"station_id": id, "manual_readings": len(body.readings or [])}
        )
        return 201, shift_detail(c, sid)


def _check_approval(request: HttpRequest, approval: Approval) -> str:
    """Verify the close approval; returns the method. Wrong passwords count toward the sign-in lockout."""
    if approval.method == "biometric":
        return "biometric"
    if not approval.password:
        raise HttpError(400, "approval_required", "enter your password to approve closing the shift")
    db = primary
    u = db.one("SELECT id, email::text AS email, password_hash FROM fms.users WHERE id = $1", [request.principal.id])
    email = u["email"] if u else ""
    failures = db.scalar(
        """SELECT count(*)::int AS n FROM fms.login_attempts
          WHERE email = $1 AND NOT success AND reason IN ('bad_password','bad_totp')
            AND attempted_at > now() - make_interval(mins => $2::int)
            AND attempted_at > coalesce((SELECT max(attempted_at) FROM fms.login_attempts WHERE email = $1 AND success), '-infinity')""",
        [email, LOCK_WINDOW_MIN],
    )
    if (failures or 0) >= MAX_FAILURES:
        raise HttpError(429, "account_locked", f"too many wrong passwords; try again in {LOCK_WINDOW_MIN} minutes")
    if not verify_password(approval.password, u["password_hash"] if u else None):
        db.execute(
            "INSERT INTO fms.login_attempts (email, ip, success, reason) VALUES ($1,$2,false,'bad_password')",
            [email, client_ip(request)],
        )
        audit(db, request, "shift.close_approval_failed", entity="user", entity_id=request.principal.id)
        raise HttpError(400, "approval_failed", "that password is not correct")
    return "password"


@router.post("/shifts/{id}/close", summary="Close the open shift (records closing totalisers and cash)")
def close_shift(request: HttpRequest, id: str, body: CloseBody):
    shift_id = path_int(id)
    require_user(request, SHIFT_ROLES)
    s = _shift_in_scope(primary, request, shift_id)
    if s["status"] != "open":
        raise HttpError(409, "shift_not_open", "this shift is already closed")
    method = _check_approval(request, body.approval)
    with tx() as c:
        s = _shift_in_scope(c, request, shift_id)
        if s["status"] != "open":
            raise HttpError(409, "shift_not_open", "this shift is already closed")
        _take_readings(c, shift_id, s["station_id"], "close", body.readings)
        c.execute(
            """UPDATE fms.shifts SET status = 'closed', closed_at = now(), closed_by = $2, cash_declared = $3,
                      notes = coalesce($4, notes)
                WHERE id = $1""",
            [shift_id, request.principal.id, body.cash_declared, body.notes],
        )
        detail = shift_detail(c, shift_id)
        audit(
            c,
            request,
            "shift.close",
            entity="shift",
            entity_id=shift_id,
            details={
                "station_id": s["station_id"],
                "approval": method,
                "totals": detail["summary"]["totals"],
                "cash_difference": detail["summary"]["cash_difference"],
            },
        )
        return detail


@router.get("/shifts/{id}", summary="One shift with readings and summary")
def get_shift(request: HttpRequest, id: str):
    shift_id = path_int(id)
    db = ro()
    _shift_in_scope(db, request, shift_id)
    return shift_detail(db, shift_id)
