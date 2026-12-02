"""Fiscal receipts: reprint on the station printer (migration 010_reprint_command.sql, routes/fiscal.py)."""

import pytest
from conftest import ST
from helpers import get, seed_telemetry, send, token_for

OPERATOR = "attendant@zambezi.local"


@pytest.fixture(scope="module")
def T():
    seed_telemetry()
    return {
        "op": token_for(OPERATOR),
        "manager": token_for("manager@zambezi.local"),
        "erb": token_for("erb@erb.local"),
        "zra": token_for("zra@zra.local"),
        "owner": token_for("owner@zambezi.local"),
    }


def _receipt(db, invoice_no: str, *, signed: bool = True, station: str = "LUS") -> int:
    db.execute(
        "UPDATE fms.fiscal_receipts SET zra_signature = $2, status = $3, station_id = $4 WHERE invoice_no = $1",
        [invoice_no, "AAAA-BBBB-CCCC-DDDD" if signed else None, "printed" if signed else "pending", ST[station]],
    )
    return db.scalar("SELECT id FROM fms.fiscal_receipts WHERE invoice_no = $1", [invoice_no])


def test_operator_reprints_a_signed_receipt_on_the_edge_printer(core_client, T, db):
    rid = _receipt(db, "TEST-1")
    r = send(core_client, T["op"], "POST", f"/api/v1/fiscal/receipts/{rid}/reprint")
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["status"] == "queued" and body["command_id"]

    cmd = db.one("SELECT type, command, expires_at - created_at AS ttl FROM fms.edge_commands WHERE id = $1", [body["command_id"]])
    assert cmd["type"] == "reprint"
    assert cmd["command"]["invoice_no"] == "TEST-1"
    assert {"pump_no", "pts_transaction_no", "tx_ended_at"} <= set(cmd["command"])
    assert cmd["ttl"].total_seconds() == 15 * 60  # only useful while the customer waits
    assert db.scalar("SELECT count(*) FROM fms.audit_log WHERE action = 'fiscal.reprint' AND entity_id = $1", [str(rid)]) == 1

    # the receipts list carries the latest reprint, and the operator can read receipts
    items = get(core_client, T["op"], f"/api/v1/fiscal/receipts?station_id={ST['LUS']}&limit=500").json()["items"]
    mine = next(i for i in items if i["invoice_no"] == "TEST-1")
    assert mine["last_reprint"]["status"] == "queued"
    assert mine["last_reprint"]["command_id"] == body["command_id"]
    assert mine["connection_mode"] == "edge"


def test_reprint_needs_a_signed_receipt_an_edge_station_and_station_staff(core_client, T, db):
    unsigned = _receipt(db, "TEST-2", signed=False)
    r = send(core_client, T["manager"], "POST", f"/api/v1/fiscal/receipts/{unsigned}/reprint")
    assert r.status_code == 409 and "not signed" in r.json()["error"]["message"]

    direct = _receipt(db, "TEST-3", station="CEN")  # CEN-0001 reports directly: no edge printer
    r = send(core_client, T["owner"], "POST", f"/api/v1/fiscal/receipts/{direct}/reprint")
    assert r.status_code == 409 and "no edge gateway" in r.json()["error"]["message"]

    rid = _receipt(db, "TEST-4")
    assert send(core_client, T["erb"], "POST", f"/api/v1/fiscal/receipts/{rid}/reprint").status_code == 403
    assert send(core_client, T["zra"], "POST", f"/api/v1/fiscal/receipts/{rid}/reprint").status_code == 403
    other = _receipt(db, "TEST-5", station="COP")  # Copper Fuels: outside the operator's station
    assert send(core_client, T["op"], "POST", f"/api/v1/fiscal/receipts/{other}/reprint").status_code == 404
    assert send(core_client, T["op"], "POST", "/api/v1/fiscal/receipts/999999999/reprint").status_code == 404


def _tx(db, n: int, station: str = "LUS") -> dict:
    return db.one(
        "SELECT id, pump_no, pts_transaction_no, ended_at, amount FROM fms.pump_transactions WHERE pts_id = 'TEST-CORE' AND station_id = $1 AND pts_transaction_no = $2",
        [ST[station], n],
    )


def test_staff_tag_a_sale_with_its_payment_type(core_client, T, db):
    t = _tx(db, 7)
    url = f"/api/v1/stations/{ST['LUS']}/transactions/{t['id']}/payment"
    r = send(core_client, T["op"], "PUT", url, {"payment_type": "mobile_money"})
    assert r.status_code == 200, r.content
    assert r.json()["payment_type"] == "mobile_money"
    assert r.json()["receipt_payment_type"] is None  # not signed yet: the invoice will carry it

    items = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/transactions?limit=500").json()["items"]
    assert next(i for i in items if i["id"] == t["id"])["payment_type"] == "mobile_money"
    assert db.scalar("SELECT count(*) FROM fms.audit_log WHERE action = 'transaction.payment_tag' AND entity_id = $1", [str(t["id"])]) == 1

    # cleared with null; unknown types are rejected; regulators and other stations cannot tag
    assert send(core_client, T["op"], "PUT", url, {"payment_type": None}).json()["payment_type"] is None
    assert send(core_client, T["op"], "PUT", url, {"payment_type": "bitcoin"}).status_code in (400, 422)
    assert send(core_client, T["erb"], "PUT", url, {"payment_type": "card"}).status_code == 403
    cop = _tx(db, 3, "COP")
    r = send(core_client, T["op"], "PUT", f"/api/v1/stations/{ST['COP']}/transactions/{cop['id']}/payment", {"payment_type": "card"})
    assert r.status_code == 404
    r = send(core_client, T["op"], "PUT", f"/api/v1/stations/{ST['LUS']}/transactions/{cop['id']}/payment", {"payment_type": "card"})
    assert r.status_code == 404  # the sale must belong to the station in the path


def test_receipts_can_be_looked_up_by_pump_and_transaction(core_client, T, db):
    t = _tx(db, 1)
    q = f"/api/v1/fiscal/receipts?station_id={ST['LUS']}&pump_no={t['pump_no']}&pts_transaction_no=1"
    items = get(core_client, T["op"], q).json()["items"]
    assert [i["invoice_no"] for i in items] == ["TEST-1"]
    assert items[0]["transaction_id"] == t["id"]


def test_staff_set_how_the_next_sale_on_a_pump_is_paid(core_client, T, db):
    db.execute("DELETE FROM fms.pump_payment_intents WHERE station_id = ANY($1::uuid[])", [[ST["LUS"], ST["CEN"]]])
    url = f"/api/v1/stations/{ST['LUS']}/pumps/2/next-payment"
    r = send(core_client, T["op"], "PUT", url, {"payment_type": "card"})
    assert r.status_code == 200, r.content
    first = r.json()["next_payment"]
    assert first["payment_type"] == "card" and first["pump_no"] == 2

    # a new choice replaces it: one open intent per pump
    second = send(core_client, T["op"], "PUT", url, {"payment_type": "mobile_money"}).json()["next_payment"]
    assert db.scalar("SELECT cancelled_at IS NOT NULL FROM fms.pump_payment_intents WHERE id = $1", [first["id"]])
    pumps = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/pumps").json()
    by_no = {p["pump_no"]: p for p in pumps}
    assert by_no[2]["next_payment"]["payment_type"] == "mobile_money"
    assert by_no[1]["next_payment"] is None

    # LUS-0001 has an edge gateway, which signs the sale itself: it gets the intent as a command
    cmds = db.query(
        "SELECT command FROM fms.edge_commands WHERE station_id = $1 AND type = 'next_payment' ORDER BY created_at", [ST["LUS"]]
    )
    assert [c["command"]["payment_type"] for c in cmds][-2:] == ["card", "mobile_money"]
    assert cmds[-1]["command"]["intent_id"] == second["id"] and cmds[-1]["command"]["pump_no"] == 2

    # null cancels
    assert send(core_client, T["op"], "PUT", url, {"payment_type": None}).json()["next_payment"] is None
    assert get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/pumps").json()[1]["next_payment"] is None
    assert db.query(
        "SELECT command->>'payment_type' AS p FROM fms.edge_commands WHERE station_id = $1 AND type = 'next_payment' ORDER BY created_at DESC LIMIT 1",
        [ST["LUS"]],
    ) == [{"p": None}]

    # a direct station gets no edge command; regulators and other stations cannot set it
    r = send(core_client, T["owner"], "PUT", f"/api/v1/stations/{ST['CEN']}/pumps/1/next-payment", {"payment_type": "cash"})
    assert r.status_code == 200
    assert db.scalar("SELECT count(*) FROM fms.edge_commands WHERE station_id = $1 AND type = 'next_payment'", [ST["CEN"]]) == 0
    assert send(core_client, T["erb"], "PUT", url, {"payment_type": "card"}).status_code == 403
    assert (
        send(core_client, T["op"], "PUT", f"/api/v1/stations/{ST['COP']}/pumps/1/next-payment", {"payment_type": "card"}).status_code == 404
    )


def test_summary_counts_every_matching_receipt_not_just_the_page(core_client, T, db):
    """The receipts list is paged; GET /fiscal/receipts/summary counts all receipts the same filters match."""
    by_status = {r["status"]: r["n"] for r in db.query("SELECT status, count(*)::int AS n FROM fms.fiscal_receipts GROUP BY status")}
    total = sum(by_status.values())
    assert total > 2, "the seed has receipts to count"

    page = get(core_client, T["zra"], "/api/v1/fiscal/receipts?limit=2").json()
    assert len(page["items"]) == 2
    s = get(core_client, T["zra"], "/api/v1/fiscal/receipts/summary?limit=2&cursor=ignored").json()
    assert s == {
        "total": total,
        "pending": by_status.get("pending", 0),
        "signed": by_status.get("signed", 0),
        "printed": by_status.get("printed", 0),
        "failed": by_status.get("failed", 0),
    }, "limit and cursor do not cut the counts"

    # the same filters as the list: status and station
    signed = get(core_client, T["zra"], "/api/v1/fiscal/receipts/summary?status=signed").json()
    assert signed["total"] == signed["signed"] == by_status.get("signed", 0)
    lus = db.scalar("SELECT count(*)::int FROM fms.fiscal_receipts WHERE station_id = $1", [ST["LUS"]])
    assert get(core_client, T["owner"], f"/api/v1/fiscal/receipts/summary?station_id={ST['LUS']}").json()["total"] == lus


def test_summary_follows_the_callers_scope(core_client, T, db):
    own = db.scalar(
        """SELECT count(*)::int FROM fms.fiscal_receipts f JOIN fms.stations s ON s.id = f.station_id
            WHERE s.company_id = (SELECT company_id FROM fms.users WHERE email = 'owner@zambezi.local')"""
    )
    assert get(core_client, T["owner"], "/api/v1/fiscal/receipts/summary").json()["total"] == own, "an owner counts only their company"
    assert get(core_client, T["manager"], f"/api/v1/fiscal/receipts/summary?station_id={ST['COP']}").status_code == 404
