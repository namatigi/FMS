"""Station shifts: open and close with nozzle totaliser readings (station operators).

A shift records every nozzle's electronic totalisers when it opens and when it closes.
Readings are taken automatically from each nozzle's latest sale (PTS-2 reports the
totalisers with every sale) unless the operator enters what the pump display shows.
At close the summary compares, per nozzle:

  meter litres     = closing - opening volume totaliser
  recorded litres  = sum of pump_transactions in the shift window

A positive difference is fuel that left the nozzle without a recorded sale (manual mode,
the theft pattern TotalizerMismatch also flags). Sales amount vs cash declared gives the
payments difference. PTS-2 sales carry no payment method, so at close the operator declares
the mobile money and card totals next to the cash counted: expected cash = sales - mobile money
- card, and the difference = (cash + mobile money + card) - recorded sales.

Closing needs the operator's approval: their own password (checked here, with the same
failure lockout as sign-in) or biometrics (checked on the device). The method is stored on the
shift. A cash difference above SHIFT_CASH_NOTE_THRESHOLD needs a note explaining it.

"Close and hand over" closes the shift and opens the next one in the same transaction, the
next shift's opening totalisers being this one's closing ones, so no fuel falls between them.
Otherwise sales made while no shift was open are reported: on the next shift (gap_before) and,
while no shift is open, on GET /stations/{id}/shifts/current (since_last_shift).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from django.http import HttpRequest
from ninja import Query, Router, Schema
from pydantic import Field

from ...common.crypto import verify_password
from ...common.db import Conn, primary, ro, tx
from ...common.errors import HttpError, not_found
from ...common.jsonutil import iso
from ...common.sqlutil import Params, round_
from ..audit import audit
from ..auth import client_ip, require_user
from ..config import config
from ..scope import assert_station_in_scope, station_id_scope
from .auth import LOCK_WINDOW_MIN, MAX_FAILURES
from .stations import CoerceInt, IsoDate, JsonInt, JsonNum, path_int, station_pumps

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
    # Non-cash takings declared from the MoMo statement / card terminal report (ZMW).
    mobile_money_declared: JsonNum | None = Field(None, ge=0, le=1e12)
    card_declared: JsonNum | None = Field(None, ge=0, le=1e12)
    notes: str | None = Field(None, max_length=2000)
    # Open the next shift straight away, starting from this shift's closing totalisers.
    handover: bool = False


class ShiftsQuery(Schema):
    limit: CoerceInt = Field(20, ge=1, le=500)
    # Optional business-date range (Africa/Lusaka) on the opening time, inclusive.
    from_: IsoDate | None = Field(None, alias="from")
    to: IsoDate | None = None


# Totaliser drop treated as a meter reset (rounding of reported totalisers is far smaller).
METER_RESET_EPS_L = 0.5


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
                  s.closed_at, s.closed_by, cu.full_name AS closed_by_name, s.cash_declared, s.notes,
                  s.previous_shift_id, s.close_approval, s.mobile_money_declared, s.card_declared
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
                   coalesce(sum(volume_l), 0) AS volume_l, coalesce(sum(amount), 0) AS amount,
                   coalesce(sum(amount) FILTER (WHERE payment_type = 'mobile_money'), 0) AS mobile_money,
                   coalesce(sum(amount) FILTER (WHERE payment_type = 'card'), 0) AS card,
                   coalesce(sum(amount) FILTER (WHERE payment_type = 'cash'), 0) AS cash,
                   count(*) FILTER (WHERE payment_type IS NOT NULL) AS tagged_count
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
    tot = {"meter_volume_l": 0.0, "recorded_volume_l": 0.0, "recorded_amount": 0.0, "tx_count": 0, "unrecorded_l": 0.0, "meter_resets": 0}
    for key in sorted(set(opening) | set(closing) | set(by_sale)):
        o, cl, sale = opening.get(key), closing.get(key), by_sale.get(key)
        end = cl["total_volume_l"] if cl else (current.get(key) or {}).get("total_volume_l")
        meter = round_(end - o["total_volume_l"]) if (o and o["total_volume_l"] is not None and end is not None) else None
        rec_v = round_(sale["volume_l"]) if sale else 0
        rec_a = round_(sale["amount"], 2) if sale else 0
        txc = sale["tx_count"] if sale else 0
        # A totaliser never runs backwards: a lower reading means the meter was reset or replaced (or
        # a reading is wrong). Its litres are unknown, and left out of the totals so they cannot
        # cancel another nozzle's unrecorded fuel.
        meter_reset = meter is not None and meter < -METER_RESET_EPS_L
        if meter_reset:
            meter = None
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
                "meter_reset": meter_reset,
            }
        )
        tot["meter_volume_l"] += meter or 0
        tot["recorded_volume_l"] += rec_v
        tot["recorded_amount"] += rec_a
        tot["tx_count"] += txc
        tot["unrecorded_l"] += unrec or 0
        tot["meter_resets"] += int(meter_reset)
    totals = {k: (v if k in ("tx_count", "meter_resets") else round_(v, 2 if k == "recorded_amount" else 3)) for k, v in tot.items()}
    pay = payments(s["cash_declared"], s["mobile_money_declared"], s["card_declared"], totals["recorded_amount"])
    # Sales tagged by payment type during the shift (migration 011): a guide for the declaration.
    pay["tagged"] = {
        "cash": round_(sum(float(r["cash"]) for r in sales), 2),
        "mobile_money": round_(sum(float(r["mobile_money"]) for r in sales), 2),
        "card": round_(sum(float(r["card"]) for r in sales), 2),
        "tx_count": sum(int(r["tagged_count"]) for r in sales),
    }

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
        "mobile_money_declared": s["mobile_money_declared"],
        "card_declared": s["card_declared"],
        "notes": s["notes"],
        "previous_shift_id": s["previous_shift_id"],
        "close_approval": s["close_approval"],
        "readings": {"open": [strip(r) for r in opening.values()], "close": [strip(r) for r in closing.values()]},
        "summary": {
            "nozzles": nozzles,
            "totals": totals,
            "cash_difference": pay["difference"],
            "payments": pay,
            "cash_note_threshold": config().shift_cash_note_threshold,
        },
        "gap_before": _gap_before(db, s, opening),
    }


def payments(cash: Any, mobile_money: Any, card: Any, recorded_amount: float) -> dict[str, Any]:
    """Declared takings vs recorded sales. difference is None until the cash is declared (shift open)."""
    mm = float(mobile_money or 0)
    cd = float(card or 0)
    total = None if cash is None else round_(float(cash) + mm + cd, 2)
    return {
        "cash": cash,
        "mobile_money": round_(mm, 2),
        "card": round_(cd, 2),
        "total_declared": total,
        # what the drawer should hold: sales not paid by mobile money or card
        "expected_cash": round_(recorded_amount - mm - cd, 2),
        "recorded_amount": recorded_amount,
        "difference": None if total is None else round_(total - recorded_amount, 2),
    }


def _sales_between(db: Conn, station_id: str, since: Any, until: Any | None) -> dict[str, Any]:
    """Recorded sales with since < ended_at <= until (now when until is None)."""
    row = db.one(
        f"""SELECT count(*)::int AS tx_count, coalesce(sum(volume_l), 0) AS volume_l, coalesce(sum(amount), 0) AS amount
              FROM fms.pump_transactions
             WHERE station_id = $1 AND ended_at > $2 AND ended_at <= {"$3" if until is not None else "now()"}""",
        [station_id, since] + ([until] if until is not None else []),
    )
    return {"tx_count": row["tx_count"], "volume_l": round_(row["volume_l"]), "amount": round_(row["amount"], 2)}


def _gap_before(db: Conn, s: dict[str, Any], opening: dict[tuple[int, int], dict[str, Any]]) -> dict[str, Any] | None:
    """Fuel that left the pumps between the previous shift's close and this shift's open (no shift open).

    meter_volume_l compares this shift's opening totalisers with the previous closing ones, so it also
    counts fuel dispensed without a recorded sale. None when there is no earlier closed shift.
    """
    prev = db.one(
        """SELECT id, closed_at FROM fms.shifts
            WHERE station_id = $1 AND status = 'closed' AND id <> $2 AND closed_at <= $3
            ORDER BY closed_at DESC LIMIT 1""",
        [s["station_id"], s["id"], s["opened_at"]],
    )
    if not prev:
        return None
    closing = {
        (r["pump_no"], r["nozzle_no"]): r["total_volume_l"]
        for r in db.query(
            "SELECT pump_no, nozzle_no, total_volume_l FROM fms.shift_readings WHERE shift_id = $1 AND kind = 'close'", [prev["id"]]
        )
    }
    meter = sum(
        (o["total_volume_l"] - closing[k])
        for k, o in opening.items()
        if k in closing and o["total_volume_l"] is not None and closing[k] is not None
    )
    sales = _sales_between(db, s["station_id"], prev["closed_at"], s["opened_at"])
    return {
        "previous_shift_id": prev["id"],
        "since": prev["closed_at"],
        "handed_over": s["previous_shift_id"] == prev["id"],
        "meter_volume_l": round_(meter),
        **sales,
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
    """Each row carries its sales, declared takings and difference, and the sales made with no shift
    open just before it (gap_*), so owners can review shifts without opening each one."""
    pr = require_user(request)
    db = ro()
    assert_station_in_scope(db, pr, id)
    p = Params([id])
    where = ["s.station_id = $1"]
    if q.from_:
        where.append(f"(s.opened_at AT TIME ZONE 'Africa/Lusaka')::date >= {p.add(q.from_)}::date")
    if q.to:
        where.append(f"(s.opened_at AT TIME ZONE 'Africa/Lusaka')::date <= {p.add(q.to)}::date")
    rows = db.query(
        f"""SELECT s.id, s.status, s.opened_at, ou.full_name AS opened_by_name, s.closed_at, cu.full_name AS closed_by_name,
                  s.cash_declared, s.mobile_money_declared, s.card_declared, s.close_approval, s.notes,
                  (s.notes IS NOT NULL AND s.notes <> '') AS has_notes, s.previous_shift_id,
                  sales.amount AS recorded_amount, sales.tx_count,
                  sales.tagged_cash, sales.tagged_mobile_money, sales.tagged_card, sales.tagged_tx_count,
                  rp.reprint_count, rp.reprint_failed,
                  gap.tx_count AS gap_tx_count, gap.amount AS gap_amount, gap.volume_l AS gap_volume_l
             FROM fms.shifts s
             LEFT JOIN fms.users ou ON ou.id = s.opened_by
             LEFT JOIN fms.users cu ON cu.id = s.closed_by
             LEFT JOIN LATERAL (
                   SELECT coalesce(sum(t.amount), 0) AS amount, count(*)::int AS tx_count,
                          -- how staff tagged the sales (migrations 011/012), next to what was declared at close
                          coalesce(sum(t.amount) FILTER (WHERE t.payment_type = 'cash'), 0) AS tagged_cash,
                          coalesce(sum(t.amount) FILTER (WHERE t.payment_type = 'mobile_money'), 0) AS tagged_mobile_money,
                          coalesce(sum(t.amount) FILTER (WHERE t.payment_type = 'card'), 0) AS tagged_card,
                          (count(*) FILTER (WHERE t.payment_type IS NOT NULL))::int AS tagged_tx_count
                     FROM fms.pump_transactions t
                    WHERE t.station_id = s.station_id AND t.ended_at > s.opened_at AND t.ended_at <= coalesce(s.closed_at, now())
             ) sales ON true
             LEFT JOIN LATERAL (
                   -- receipts reprinted at the station during the shift (migration 010)
                   SELECT count(*)::int AS reprint_count,
                          (count(*) FILTER (WHERE e.status IN ('failed', 'expired')))::int AS reprint_failed
                     FROM fms.edge_commands e
                    WHERE e.station_id = s.station_id AND e.type = 'reprint'
                      AND e.created_at > s.opened_at AND e.created_at <= coalesce(s.closed_at, now())
             ) rp ON true
             LEFT JOIN LATERAL (
                   SELECT closed_at FROM fms.shifts pv
                    WHERE pv.station_id = s.station_id AND pv.status = 'closed' AND pv.id <> s.id AND pv.closed_at <= s.opened_at
                    ORDER BY pv.closed_at DESC LIMIT 1
             ) prev ON true
             LEFT JOIN LATERAL (
                   SELECT count(*)::int AS tx_count, coalesce(sum(t.amount), 0) AS amount, coalesce(sum(t.volume_l), 0) AS volume_l
                     FROM fms.pump_transactions t
                    WHERE prev.closed_at IS NOT NULL AND t.station_id = s.station_id
                      AND t.ended_at > prev.closed_at AND t.ended_at <= s.opened_at
             ) gap ON true
            WHERE {" AND ".join(where)} ORDER BY s.opened_at DESC LIMIT {p.add(q.limit)}""",
        p.values,
    )
    threshold = config().shift_cash_note_threshold
    for r in rows:
        r["recorded_amount"] = round_(r["recorded_amount"], 2)
        r["gap_amount"] = round_(r["gap_amount"], 2)
        for k in ("tagged_cash", "tagged_mobile_money", "tagged_card"):
            r[k] = round_(r[k], 2)
        r["gap_volume_l"] = round_(r["gap_volume_l"])
        pay = payments(r["cash_declared"], r["mobile_money_declared"], r["card_declared"], r["recorded_amount"])
        r["cash_difference"] = pay["difference"] if r["status"] == "closed" else None
        r["cash_note_threshold"] = threshold
    return rows


class AttendantsQuery(Schema):
    # Business-date range (Africa/Lusaka) on the sale time, inclusive; defaults to today.
    from_: IsoDate | None = Field(None, alias="from")
    to: IsoDate | None = None


@router.get("/stations/{id}/attendants", summary="Sales per attendant over a business-date range")
def sales_by_attendant(request: HttpRequest, id: str, q: Query[AttendantsQuery]):
    """Takings per attendant (migration 014), with how the sales were paid.

    A sale's attendant: the holder of its tag (attendant_tags.attendant_name), else the attendant set
    up as its PTS-2 user (pts_attendants), else "PTS-2 user N", else "Unidentified".
    """
    pr = require_user(request)
    db = ro()
    assert_station_in_scope(db, pr, id)
    day = "(now() AT TIME ZONE 'Africa/Lusaka')::date"
    p = Params([id])
    lo = f"{p.add(q.from_)}::date" if q.from_ else day
    hi = f"{p.add(q.to)}::date" if q.to else day
    rows = db.query(
        f"""WITH s AS (
              SELECT pt.*, nullif(btrim(pt.tag), '') AS tg
                FROM fms.pump_transactions pt
               WHERE pt.station_id = $1
                 AND pt.ended_at >= ({lo}::timestamp AT TIME ZONE 'Africa/Lusaka')
                 AND pt.ended_at < (({hi} + 1)::timestamp AT TIME ZONE 'Africa/Lusaka'))
            SELECT coalesce(at.attendant_name, pa.name,
                            CASE WHEN s.pts_user_id IS NOT NULL THEN 'PTS-2 user ' || s.pts_user_id END,
                            'Unidentified') AS attendant,
                   (at.attendant_name IS NOT NULL OR pa.name IS NOT NULL) AS named,
                   count(*)::int AS tx_count,
                   coalesce(sum(s.volume_l), 0) AS volume_l,
                   coalesce(sum(s.amount), 0) AS amount,
                   coalesce(sum(s.amount) FILTER (WHERE s.payment_type = 'cash'), 0) AS tagged_cash,
                   coalesce(sum(s.amount) FILTER (WHERE s.payment_type = 'mobile_money'), 0) AS tagged_mobile_money,
                   coalesce(sum(s.amount) FILTER (WHERE s.payment_type = 'card'), 0) AS tagged_card,
                   coalesce(sum(s.amount) FILTER (WHERE s.payment_type IS NULL), 0) AS untagged,
                   min(s.ended_at) AS first_sale_at, max(s.ended_at) AS last_sale_at
              FROM s
              LEFT JOIN fms.attendant_tags at
                     ON at.station_id = s.station_id AND lower(at.tag) = lower(s.tg) AND at.attendant_name IS NOT NULL
              LEFT JOIN fms.pts_attendants pa ON pa.station_id = s.station_id AND pa.pts_user_id = s.pts_user_id
             GROUP BY 1, 2
             ORDER BY amount DESC, attendant""",
        p.values,
    )
    for r in rows:
        r["volume_l"] = round_(r["volume_l"], 3)
        for k in ("amount", "tagged_cash", "tagged_mobile_money", "tagged_card", "untagged"):
            r[k] = round_(r[k], 2)
    return rows


@router.get("/stations/{id}/shifts/current", summary="The open shift with its running summary, or {shift: null}")
def current_shift(request: HttpRequest, id: str):
    pr = require_user(request)
    db = ro()
    assert_station_in_scope(db, pr, id)
    sid = db.scalar("SELECT id FROM fms.shifts WHERE station_id = $1 AND status = 'open'", [id])
    if sid:
        return {"shift": shift_detail(db, sid)}
    # No shift open: sales since the last one closed are not in any shift.
    last = db.one("SELECT id, closed_at FROM fms.shifts WHERE station_id = $1 AND status = 'closed' ORDER BY closed_at DESC LIMIT 1", [id])
    since = {"last_shift_id": last["id"], "since": last["closed_at"], **_sales_between(db, id, last["closed_at"], None)} if last else None
    return {"shift": None, "since_last_shift": since}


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


# Tagged mobile money / card above what was declared by more than this (K) raises an alert.
UNDECLARED_TOLERANCE = 0.5


def undeclared_non_cash(detail: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Mobile money and card tagged by staff during the shift but missing from the declaration."""
    pay = detail["summary"]["payments"]
    tagged = pay.get("tagged") or {}
    out: dict[str, dict[str, float]] = {}
    for kind, declared in (("mobile_money", detail.get("mobile_money_declared")), ("card", detail.get("card_declared"))):
        t = float(tagged.get(kind) or 0)
        d = float(declared or 0)
        if t - d > UNDECLARED_TOLERANCE:
            out[kind] = {"tagged": round_(t, 2), "declared": round_(d, 2), "missing": round_(t - d, 2)}
    return out


def _alert_undeclared(c: Conn, detail: dict[str, Any], closed_by: str | None) -> int | None:
    """At close: alert the owner when tagged mobile money or card was not declared.

    Staff tag sales as mobile money or card (migrations 011/012); a declaration below that means
    non-cash takings went missing or were mis-declared, so the owner and the station's managers are
    told at once (fms.alerts + a notify job: email / SMS / push), not only in the shift report.
    """
    missing = undeclared_non_cash(detail)
    if not missing:
        return None
    label = {"mobile_money": "mobile money", "card": "card"}
    parts = [f"{label[k]} K {v['missing']:,.2f} (tagged K {v['tagged']:,.2f}, declared K {v['declared']:,.2f})" for k, v in missing.items()]
    who = f" by {closed_by}" if closed_by else ""
    message = f"Shift closed{who} with tagged non-cash sales not declared: {'; '.join(parts)}."
    data = {"shift_id": detail["id"], "closed_by": closed_by, **missing}
    row = c.one(
        """INSERT INTO fms.alerts (station_id, occurred_at, device_type, device_no, code, severity, message, data)
           VALUES ($1, $2, 'shift', $3, 'UndeclaredNonCash', 'warning', $4, $5::jsonb)
           ON CONFLICT DO NOTHING
        RETURNING id, occurred_at""",
        [detail["station_id"], detail["closed_at"], detail["id"], message, json.dumps(data)],
    )
    if not row:
        return None
    alert = {
        "id": row["id"],
        "station_id": detail["station_id"],
        "occurred_at": iso(row["occurred_at"]),
        "device_type": "shift",
        "device_no": detail["id"],
        "code": "UndeclaredNonCash",
        "severity": "warning",
        "message": message,
        "data": data,
    }
    # Notified although only a warning: it is about money. Same job the critical alerts use.
    c.execute(
        """INSERT INTO fms.jobs (kind, payload, dedupe_key) VALUES ('notify', $1::jsonb, $2)
           ON CONFLICT (dedupe_key) DO NOTHING""",
        [json.dumps({"station_id": detail["station_id"], "alert_id": row["id"], "alert": alert}), f"notify:alert:{row['id']}"],
    )
    return row["id"]


def _hand_over(c: Conn, request: HttpRequest, shift_id: int, station_id: str, at: Any) -> int:
    """Open the next shift at the moment this one closed, starting from its closing totalisers."""
    next_id = c.scalar(
        """INSERT INTO fms.shifts (station_id, opened_by, opened_at, previous_shift_id)
           VALUES ($1, $2, $3, $4) RETURNING id""",
        [station_id, request.principal.id, at, shift_id],
    )
    c.execute(
        """INSERT INTO fms.shift_readings (shift_id, kind, pump_no, nozzle_no, product_code, total_volume_l, total_amount, source)
           SELECT $2, 'open', pump_no, nozzle_no, product_code, total_volume_l, total_amount, source
             FROM fms.shift_readings WHERE shift_id = $1 AND kind = 'close'""",
        [shift_id, next_id],
    )
    audit(c, request, "shift.open", entity="shift", entity_id=next_id, details={"station_id": station_id, "handover_from": shift_id})
    return next_id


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
        note = (body.notes or "").strip() or None
        if body.cash_declared is not None:
            opened_at = c.scalar("SELECT opened_at FROM fms.shifts WHERE id = $1", [shift_id])
            recorded = _sales_between(c, s["station_id"], opened_at, None)["amount"]
            diff = payments(body.cash_declared, body.mobile_money_declared, body.card_declared, recorded)["difference"]
            limit = config().shift_cash_note_threshold
            if abs(diff) > limit and not note:
                raise HttpError(
                    400,
                    "note_required",
                    f"the takings are {'over' if diff > 0 else 'short'} by K {abs(diff):,.2f}; add a note explaining it",
                )
        _take_readings(c, shift_id, s["station_id"], "close", body.readings)
        closed_at = c.scalar(
            """UPDATE fms.shifts SET status = 'closed', closed_at = now(), closed_by = $2, cash_declared = $3,
                      notes = coalesce($4, notes), close_approval = $5, mobile_money_declared = $6, card_declared = $7
                WHERE id = $1 RETURNING closed_at""",
            [shift_id, request.principal.id, body.cash_declared, note, method, body.mobile_money_declared, body.card_declared],
        )
        next_id = _hand_over(c, request, shift_id, s["station_id"], closed_at) if body.handover else None
        detail = shift_detail(c, shift_id)
        alert_id = _alert_undeclared(c, detail, (detail.get("closed_by") or {}).get("name"))
        if alert_id is not None:
            detail["undeclared_alert_id"] = alert_id
        audit(
            c,
            request,
            "shift.close",
            entity="shift",
            entity_id=shift_id,
            details={
                "station_id": s["station_id"],
                "approval": method,
                "handover_to": next_id,
                "totals": detail["summary"]["totals"],
                "cash_difference": detail["summary"]["cash_difference"],
            },
        )
        if next_id is not None:
            detail["next_shift"] = shift_detail(c, next_id)
        return detail


@router.get("/shifts/{id}", summary="One shift with readings and summary")
def get_shift(request: HttpRequest, id: str):
    shift_id = path_int(id)
    db = ro()
    _shift_in_scope(db, request, shift_id)
    return shift_detail(db, shift_id)
