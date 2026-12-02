"""Port of services/core-api/src/routes/fiscal.ts."""

from __future__ import annotations

import json
import uuid
from typing import Literal

from django.http import HttpRequest
from ninja import Query, Router, Schema
from pydantic import Field

from ...common.db import ro, tx
from ...common.errors import conflict, not_found
from ...common.jsonutil import iso
from ...common.sqlutil import Params
from ..audit import audit
from ..auth import require_user
from ..scope import assert_station_in_scope, station_scope
from .stations import CoerceInt, IsoDateTime, keyset_cursor, page_of

router = Router(tags=["fiscal"])

RECEIPT_READERS = ["platform_admin", "owner", "manager", "operator", "zra_auditor", "erb_national", "erb_provincial"]
# Station staff and their owner reprint for customers; regulators only read.
REPRINTERS = ["platform_admin", "owner", "manager", "operator"]
REPRINT_TTL_MIN = 15


class ReceiptsQuery(Schema):
    station_id: str | None = None
    status: Literal["pending", "signed", "failed", "printed"] | None = None
    from_: IsoDateTime | None = Field(None, alias="from")
    to: IsoDateTime | None = None
    pump_no: CoerceInt | None = None
    pts_transaction_no: CoerceInt | None = None
    limit: CoerceInt = Field(100, ge=1, le=500)
    cursor: str | None = None


def _receipt_filters(pr, q: ReceiptsQuery, p: Params) -> list[str]:
    """WHERE conditions (receipts `f`, stations `s`) shared by the list and its summary."""
    where = [station_scope(pr, p)]
    if q.station_id:
        where.append(f"f.station_id = {p.add(q.station_id)}")
    if q.status:
        where.append(f"f.status = {p.add(q.status)}")
    if q.pump_no is not None:
        where.append(f"f.pump_no = {p.add(q.pump_no)}")
    if q.pts_transaction_no is not None:
        where.append(f"f.pts_transaction_no = {p.add(q.pts_transaction_no)}")
    if q.from_:
        where.append(f"f.tx_ended_at >= {p.add(q.from_)}::timestamptz")
    if q.to:
        where.append(f"f.tx_ended_at < {p.add(q.to)}::timestamptz")
    return where


@router.get("/fiscal/receipts/summary", summary="Receipt counts by status for the same filters as the list")
def receipts_summary(request: HttpRequest, q: Query[ReceiptsQuery]):
    """{total, pending, signed, printed, failed} over every receipt the filters match (the list
    itself is paged, so its rows cannot be counted for totals). limit and cursor are ignored."""
    pr = require_user(request, RECEIPT_READERS)
    db = ro()
    if q.station_id:
        assert_station_in_scope(db, pr, q.station_id)
    p = Params()
    where = _receipt_filters(pr, q, p)
    row = db.one(
        f"""SELECT count(*)::int AS total,
                   count(*) FILTER (WHERE f.status = 'pending')::int AS pending,
                   count(*) FILTER (WHERE f.status = 'signed')::int AS signed,
                   count(*) FILTER (WHERE f.status = 'printed')::int AS printed,
                   count(*) FILTER (WHERE f.status = 'failed')::int AS failed
              FROM fms.fiscal_receipts f
              JOIN fms.stations s ON s.id = f.station_id
             WHERE {" AND ".join(where)}""",
        p.values,
    )
    return row


@router.get("/fiscal/receipts", summary="ZRA Smart Invoice fiscal receipts, newest first")
def list_receipts(request: HttpRequest, q: Query[ReceiptsQuery]):
    pr = require_user(request, RECEIPT_READERS)
    db = ro()
    if q.station_id:
        assert_station_in_scope(db, pr, q.station_id)
    p = Params()
    where = _receipt_filters(pr, q, p)
    kc = keyset_cursor(q.cursor, p, "(f.tx_ended_at, f.id)")
    if kc:
        where.append(kc)
    rows = db.query(
        f"""SELECT f.id, f.station_id, s.code AS station_code, s.name AS station_name, f.pump_no, f.pts_transaction_no, f.tx_ended_at,
                f.invoice_no, f.status, f.fiscalised_by, f.zra_rcpt_no, f.zra_tot_rcpt_no, f.zra_internal_data, f.zra_signature,
                f.zra_sdc_id, f.zra_mrc_no, f.zra_qr_url, f.zra_signed_at, f.printed_at, f.attempts, f.last_error, f.created_at,
                pt.volume_l, pt.amount, pt.product_code, pt.nozzle_no, pt.price AS unit_price,
                c.name AS company_name, c.zra_tpin AS company_tpin,
                s.address AS station_address, s.town AS station_town, s.district AS station_district,
                f.request->'sale'->'lines' AS sale_lines, f.request->'sale'->>'payment_type' AS payment_type,
                s.connection_mode, rp.last_reprint, pt.id AS transaction_id, pt.payment_type AS tagged_payment_type,
                to_char(f.tx_ended_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS _k
           FROM fms.fiscal_receipts f
           JOIN fms.stations s ON s.id = f.station_id
           LEFT JOIN fms.companies c ON c.id = s.company_id
           LEFT JOIN LATERAL (
                SELECT jsonb_build_object('command_id', e.id, 'status', e.status, 'requested_at', e.created_at,
                                          'completed_at', e.completed_at, 'error', e.result->>'error') AS last_reprint
                  FROM fms.edge_commands e
                 WHERE e.type = 'reprint' AND e.station_id = f.station_id AND e.command->>'invoice_no' = f.invoice_no
                 ORDER BY e.created_at DESC LIMIT 1) rp ON true
           LEFT JOIN fms.pump_transactions pt ON pt.station_id = f.station_id AND pt.pump_no = f.pump_no
                 AND pt.pts_transaction_no = f.pts_transaction_no AND pt.ended_at = f.tx_ended_at
          WHERE {" AND ".join(where)}
          ORDER BY f.tx_ended_at DESC, f.id DESC LIMIT {q.limit + 1}""",
        p.values,
    )
    return page_of(rows, q.limit)


@router.post("/fiscal/receipts/{id}/reprint", summary="Reprint a signed receipt on the station's receipt printer")
def reprint_receipt(request: HttpRequest, id: int):
    """Queue a 'reprint' command for the station's edge gateway (db/migrations/010_reprint_command.sql).

    Only stations with an edge gateway have a receipt printer; the receipt must be signed by ZRA.
    The command expires after REPRINT_TTL_MIN minutes: a reprint is only useful while the customer waits.
    """
    pr = require_user(request, REPRINTERS)
    with tx() as c:
        r = c.one(
            """SELECT f.id, f.station_id, f.pump_no, f.pts_transaction_no, f.tx_ended_at, f.invoice_no, f.status,
                      f.zra_signature, s.connection_mode
                 FROM fms.fiscal_receipts f JOIN fms.stations s ON s.id = f.station_id
                WHERE f.id = $1""",
            [id],
        )
        if not r:
            raise not_found("receipt")
        assert_station_in_scope(c, pr, str(r["station_id"]))
        if not r["zra_signature"] or r["status"] not in ("signed", "printed"):
            raise conflict("the receipt is not signed by ZRA yet, so it cannot be printed")
        if r["connection_mode"] != "edge":
            raise conflict("this station has no edge gateway with a receipt printer")
        command = {
            "id": str(uuid.uuid4()),
            "type": "reprint",
            "pump_no": r["pump_no"],
            "pts_transaction_no": r["pts_transaction_no"],
            "tx_ended_at": iso(r["tx_ended_at"]),
            "invoice_no": r["invoice_no"],
        }
        row = c.one(
            """INSERT INTO fms.edge_commands (id, station_id, type, command, created_by, expires_at)
               VALUES ($1, $2, 'reprint', $3, $4, now() + make_interval(mins => $5))
               RETURNING id AS command_id, status, created_at AS requested_at, expires_at""",
            [command["id"], r["station_id"], json.dumps(command, separators=(",", ":")), pr.id, REPRINT_TTL_MIN],
        )
        audit(
            c,
            request,
            "fiscal.reprint",
            entity="fiscal_receipt",
            entity_id=r["id"],
            details={"invoice_no": r["invoice_no"], "command_id": command["id"]},
        )
    return row
