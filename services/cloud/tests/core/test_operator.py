"""Station operator role and shifts (migration 006_station_operator.sql, routes/shifts.py)."""

import pytest
from conftest import PASSWORD, ST
from helpers import get, seed_telemetry, send, token_for

OPERATOR = "attendant@zambezi.local"
BY_PASSWORD = {"method": "password", "password": PASSWORD}


@pytest.fixture(scope="module")
def T():
    seed_telemetry()
    return {"op": token_for(OPERATOR), "owner": token_for("owner@zambezi.local"), "admin": token_for("admin@fms.local")}


def _backdate(db, shift_id: int) -> None:
    """Move a test shift's opening 30 s into the past.

    Sales are put just after the opening, and the shift counts sales up to the database's now().
    Docker's VM steps its clock back when it resyncs with the host (after the PC sleeps), so with
    only milliseconds between the two a sale could fall "after" now() and not be counted. 30 s is
    well beyond those steps, and still after the newest seeded sale (seed_telemetry: 60 s old).
    """
    db.execute("UPDATE fms.shifts SET opened_at = opened_at - interval '30 seconds' WHERE id = $1", [shift_id])


@pytest.fixture(autouse=True)
def _clean(db):
    db.execute("DELETE FROM fms.shifts WHERE station_id = $1", [ST["LUS"]])
    db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'TEST-SHIFT'")
    yield
    db.execute("DELETE FROM fms.shifts WHERE station_id = $1", [ST["LUS"]])
    db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'TEST-SHIFT'")


def test_operator_sees_only_their_station(core_client, T):
    r = get(core_client, T["op"], "/api/v1/stations")
    assert r.status_code == 200
    assert [s["code"] for s in r.json()["items"]] == ["LUS-0001"]
    assert get(core_client, T["op"], f"/api/v1/stations/{ST['COP']}").status_code == 404
    assert get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/pumps").status_code == 200
    assert get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/tanks").status_code == 200


def test_operator_actions_allowed_and_forbidden(core_client, T, db):
    # may acknowledge an alert at their station
    alert_id = db.scalar("SELECT id FROM fms.alerts WHERE station_id = $1 AND code = 'TestLowProduct'", [ST["LUS"]])
    assert send(core_client, T["op"], "POST", f"/api/v1/alerts/{alert_id}/ack", {"note": "checked dip"}).status_code == 200
    # may record delivery paperwork
    dlv = db.scalar("SELECT id FROM fms.tank_deliveries WHERE station_id = $1 ORDER BY id DESC LIMIT 1", [ST["LUS"]])
    r = send(core_client, T["op"], "PATCH", f"/api/v1/deliveries/{dlv}", {"delivery_note_no": "DN-42", "invoiced_volume_l": 20000})
    assert r.status_code == 200 and r.json()["delivery_note_no"] == "DN-42"
    # may not change prices or use the regulator API
    r = send(core_client, T["op"], "PUT", f"/api/v1/stations/{ST['LUS']}/prices", {"prices": [{"pts_grade_id": 1, "price": 30}]})
    assert r.status_code == 403
    assert get(core_client, T["op"], "/api/v1/regulator/overview").status_code == 403


def test_shift_open_close_with_meter_vs_recorded(core_client, T, db):
    readings = [{"pump_no": 1, "nozzle_no": 1, "total_volume_l": 1000.0, "total_amount": 31850.0}]
    r = send(core_client, T["op"], "POST", f"/api/v1/stations/{ST['LUS']}/shifts", {"readings": readings, "notes": "morning"})
    assert r.status_code == 201, r.content
    shift = r.json()
    _backdate(db, shift["id"])
    assert shift["status"] == "open" and shift["opened_by"]["name"] == "Cairo Road Shift Supervisor"
    p1n1 = next(x for x in shift["readings"]["open"] if x["pump_no"] == 1 and x["nozzle_no"] == 1)
    assert p1n1["source"] == "manual" and p1n1["total_volume_l"] == 1000
    assert all(x["source"] == "auto" for x in shift["readings"]["open"] if (x["pump_no"], x["nozzle_no"]) != (1, 1))

    # only one open shift per station
    again = send(core_client, T["owner"], "POST", f"/api/v1/stations/{ST['LUS']}/shifts", {})
    assert again.status_code == 409 and again.json()["error"]["code"] == "shift_already_open"
    cur = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/shifts/current").json()["shift"]
    assert cur["id"] == shift["id"]

    # two recorded sales on pump 1 / nozzle 1 during the shift: 50 L
    db.execute(
        """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                              tank_no, ended_at, volume_l, price, amount)
           SELECT $1, 'TEST-SHIFT', g, 1, 1, 1, 'PETROL', 1, s.opened_at + make_interval(secs => g / 1000.0), 25, 31.85, 796.25
             FROM fms.shifts s, generate_series(1, 2) g WHERE s.id = $2""",
        [ST["LUS"], shift["id"]],
    )
    # close: the meter moved 60 L, so 10 L left the nozzle without a recorded sale; cash short by K 92.50
    close = [{"pump_no": 1, "nozzle_no": 1, "total_volume_l": 1060.0, "total_amount": 33761.0}]
    r = send(
        core_client,
        T["op"],
        "POST",
        f"/api/v1/shifts/{shift['id']}/close",
        {"readings": close, "cash_declared": 1500, "notes": "short: card sale", "approval": BY_PASSWORD},
    )
    assert r.status_code == 200, r.content
    done = r.json()
    assert done["status"] == "closed" and done["closed_by"]["name"] == "Cairo Road Shift Supervisor"
    n = next(x for x in done["summary"]["nozzles"] if x["pump_no"] == 1 and x["nozzle_no"] == 1)
    assert n["meter_volume_l"] == 60 and n["recorded_volume_l"] == 50 and n["unrecorded_l"] == 10 and n["tx_count"] == 2
    assert n["recorded_amount"] == 1592.5
    assert done["summary"]["cash_difference"] == -92.5

    # closed shifts can't close again; history and detail are readable, current is empty
    assert (
        send(core_client, T["op"], "POST", f"/api/v1/shifts/{shift['id']}/close", {"approval": BY_PASSWORD}).json()["error"]["code"]
        == "shift_not_open"
    )
    assert get(core_client, T["op"], f"/api/v1/shifts/{shift['id']}").json()["status"] == "closed"
    hist = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/shifts").json()
    assert hist[0]["id"] == shift["id"] and hist[0]["closed_by_name"] == "Cairo Road Shift Supervisor"
    cur = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/shifts/current").json()
    assert cur["shift"] is None and cur["since_last_shift"]["last_shift_id"] == shift["id"]
    # audit trail
    assert (
        db.scalar("SELECT count(*) FROM fms.audit_log WHERE action IN ('shift.open', 'shift.close') AND entity_id = $1", [str(shift["id"])])
        == 2
    )


def test_a_meter_that_went_backwards_is_flagged_not_netted(core_client, T, db):
    """A lower closing totaliser means a reset or replaced meter: its litres are unknown and must not
    cancel another nozzle's unrecorded fuel in the shift totals."""
    opening = [
        {"pump_no": 1, "nozzle_no": 1, "total_volume_l": 1000.0},
        {"pump_no": 1, "nozzle_no": 2, "total_volume_l": 5000.0},
    ]
    r = send(core_client, T["op"], "POST", f"/api/v1/stations/{ST['LUS']}/shifts", {"readings": opening})
    assert r.status_code == 201, r.content
    sid = r.json()["id"]
    closing = [
        {"pump_no": 1, "nozzle_no": 1, "total_volume_l": 1080.0},  # 80 L by meter, no sales: 80 L unrecorded
        {"pump_no": 1, "nozzle_no": 2, "total_volume_l": 200.0},  # went backwards: reset or replaced
    ]
    body = {"readings": closing, "cash_declared": 0, "notes": "meter on 1/2 replaced", "approval": BY_PASSWORD}
    r = send(core_client, T["op"], "POST", f"/api/v1/shifts/{sid}/close", body)
    assert r.status_code == 200, r.content
    summary = r.json()["summary"]
    by = {(n["pump_no"], n["nozzle_no"]): n for n in summary["nozzles"]}
    assert by[(1, 1)]["unrecorded_l"] == 80 and by[(1, 1)]["meter_reset"] is False
    assert by[(1, 2)]["meter_reset"] is True
    assert by[(1, 2)]["meter_volume_l"] is None and by[(1, 2)]["unrecorded_l"] is None
    assert summary["totals"]["meter_resets"] == 1
    assert summary["totals"]["unrecorded_l"] >= 80, "the reset nozzle does not cancel the 80 L"


def test_shifts_are_scoped(core_client, T):
    erb = token_for("erb@erb.local")
    assert send(core_client, erb, "POST", f"/api/v1/stations/{ST['LUS']}/shifts", {}).status_code == 403
    other = token_for("owner@zambezi.local")
    r = send(core_client, other, "POST", f"/api/v1/stations/{ST['COP']}/shifts", {})  # Copper Fuels station
    assert r.status_code == 404


def test_admin_operator_needs_exactly_one_station(core_client, T):
    base = {
        "email": "op2@test.local",
        "full_name": "Op Two",
        "password": "Secret123!x",
        "role": "operator",
        "company_id": "11111111-1111-1111-1111-111111111111",
    }
    assert send(core_client, T["admin"], "POST", "/api/v1/admin/users", base).status_code == 400
    two = {**base, "station_ids": [ST["LUS"], ST["CEN"]]}
    assert send(core_client, T["admin"], "POST", "/api/v1/admin/users", two).status_code == 400
    r = send(core_client, T["admin"], "POST", "/api/v1/admin/users", {**base, "station_ids": [ST["LUS"]]})
    assert r.status_code == 201, r.content
    uid = r.json()["id"]
    # renaming keeps the station without resending it
    assert send(core_client, T["admin"], "PATCH", f"/api/v1/admin/users/{uid}", {"full_name": "Op 2"}).status_code == 200


def _open(core_client, T):
    from fms_cloud.common.db import primary

    r = send(core_client, T["op"], "POST", f"/api/v1/stations/{ST['LUS']}/shifts", {})
    assert r.status_code in (200, 201), r.content
    _backdate(primary, r.json()["id"])
    return r.json()["id"]


def test_close_needs_approval(core_client, T, db):
    db.execute("DELETE FROM fms.login_attempts WHERE email = $1", [OPERATOR])
    sid = _open(core_client, T)
    url = f"/api/v1/shifts/{sid}/close"
    # no approval at all: rejected by validation, shift stays open
    assert send(core_client, T["op"], "POST", url, {"cash_declared": 0}).status_code in (400, 422)
    # password method without a password
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "approval": {"method": "password"}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "approval_required"
    # wrong password: rejected, counted as a failed sign-in, audited
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "approval": {"method": "password", "password": "wrong-pass"}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "approval_failed"
    assert db.scalar("SELECT count(*)::int FROM fms.login_attempts WHERE email = $1 AND reason = 'bad_password'", [OPERATOR]) == 1
    assert db.scalar("SELECT status FROM fms.shifts WHERE id = $1", [sid]) == "open"
    # biometric approval (verified on the device) closes it, and the audit log records the method
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "approval": {"method": "biometric"}})
    assert r.status_code == 200, r.content
    assert (
        db.scalar("SELECT details->>'approval' FROM fms.audit_log WHERE action = 'shift.close' AND entity_id = $1", [str(sid)])
        == "biometric"
    )
    db.execute("DELETE FROM fms.login_attempts WHERE email = $1", [OPERATOR])


def test_close_locked_after_repeated_wrong_passwords(core_client, T, db):
    db.execute("DELETE FROM fms.login_attempts WHERE email = $1", [OPERATOR])
    sid = _open(core_client, T)
    url = f"/api/v1/shifts/{sid}/close"
    bad = {"cash_declared": 0, "approval": {"method": "password", "password": "wrong-pass"}}
    for _ in range(5):
        assert send(core_client, T["op"], "POST", url, bad).json()["error"]["code"] == "approval_failed"
    # locked now, even with the right password
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "approval": BY_PASSWORD})
    assert r.status_code == 429 and r.json()["error"]["code"] == "account_locked"
    db.execute("DELETE FROM fms.login_attempts WHERE email = $1", [OPERATOR])


def _diag(db, shift_id: int) -> dict:
    """Shift and sale times, for a failure message if a sale is not counted in its shift (see _backdate)."""
    return {
        "shift": db.one(
            "SELECT id, status, opened_at, closed_at, now() AS db_now, clock_timestamp() AS db_clock FROM fms.shifts WHERE id = $1",
            [shift_id],
        ),
        "sales": db.query(
            "SELECT ended_at, amount, payment_type FROM fms.pump_transactions WHERE pts_id = 'TEST-SHIFT' ORDER BY ended_at DESC LIMIT 3"
        ),
    }


def _sale(db, shift_id: int | None, amount: float, at_sql: str = "s.opened_at + interval '1 millisecond'"):
    """One recorded sale at LUS (pump 1 nozzle 1); `at_sql` is evaluated with the shift as `s`."""
    db.execute(
        f"""INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                               tank_no, ended_at, volume_l, price, amount)
            SELECT $1, 'TEST-SHIFT', floor(random() * 1e9)::int, 1, 1, 1, 'PETROL', 1, {at_sql}, $3 / 31.85, 31.85, $3
              FROM fms.shifts s WHERE s.id = $2""",
        [ST["LUS"], shift_id, amount],
    )


def test_cash_difference_above_threshold_needs_a_note(core_client, T, db):
    sid = _open(core_client, T)
    _sale(db, sid, 796.25)
    url = f"/api/v1/shifts/{sid}/close"
    # K 0 declared against K 796.25 of sales: short by more than the K 50 threshold, no note
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "approval": BY_PASSWORD})
    assert r.status_code == 400 and r.json()["error"]["code"] == "note_required"
    assert "short by K 796.25" in r.json()["error"]["message"]
    assert db.scalar("SELECT status FROM fms.shifts WHERE id = $1", [sid]) == "open"
    # a blank note doesn't count
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 0, "notes": "  ", "approval": BY_PASSWORD})
    assert r.json()["error"]["code"] == "note_required"
    # within the threshold no note is needed
    r = send(core_client, T["op"], "POST", url, {"cash_declared": 780, "approval": BY_PASSWORD})
    assert r.status_code == 200, r.content
    done = r.json()
    assert done["summary"]["cash_difference"] == -16.25 and done["summary"]["cash_note_threshold"] == 50
    assert done["close_approval"] == "password"


def test_close_with_note_explains_the_difference(core_client, T, db):
    sid = _open(core_client, T)
    _sale(db, sid, 796.25)
    r = send(
        core_client,
        T["op"],
        "POST",
        f"/api/v1/shifts/{sid}/close",
        {"cash_declared": 0, "notes": "Paid by mobile money", "approval": {"method": "biometric"}},
    )
    assert r.status_code == 200, r.content
    assert r.json()["notes"] == "Paid by mobile money" and r.json()["close_approval"] == "biometric"


def test_handover_opens_the_next_shift_from_the_closing_readings(core_client, T, db):
    sid = _open(core_client, T)
    r = send(core_client, T["op"], "POST", f"/api/v1/shifts/{sid}/close", {"cash_declared": 0, "approval": BY_PASSWORD, "handover": True})
    assert r.status_code == 200, r.content
    done = r.json()
    nxt = done["next_shift"]
    assert done["status"] == "closed" and nxt["status"] == "open" and nxt["previous_shift_id"] == sid
    assert nxt["opened_at"] == done["closed_at"]
    closing = {(x["pump_no"], x["nozzle_no"]): x["total_volume_l"] for x in done["readings"]["close"]}
    opening = {(x["pump_no"], x["nozzle_no"]): x["total_volume_l"] for x in nxt["readings"]["open"]}
    assert opening == closing and opening
    # nothing can fall between the two shifts
    gap = nxt["gap_before"]
    assert gap["previous_shift_id"] == sid and gap["handed_over"] is True
    assert gap["tx_count"] == 0 and gap["meter_volume_l"] == 0
    # it is the current shift now
    cur = get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/shifts/current").json()
    assert cur["shift"]["id"] == nxt["id"]
    assert db.scalar(
        "SELECT details->>'handover_from' FROM fms.audit_log WHERE action = 'shift.open' AND entity_id = $1", [str(nxt["id"])]
    ) == str(sid)


def test_sales_between_shifts_are_reported(core_client, T, db):
    first = _open(core_client, T)
    assert (
        send(core_client, T["op"], "POST", f"/api/v1/shifts/{first}/close", {"cash_declared": 0, "approval": BY_PASSWORD}).status_code
        == 200
    )
    # pretend it closed 10 minutes ago and a sale happened 5 minutes ago, with no shift open
    db.execute("UPDATE fms.shifts SET closed_at = now() - interval '10 minutes' WHERE id = $1", [first])
    url = f"/api/v1/stations/{ST['LUS']}/shifts/current"
    before = get(core_client, T["op"], url).json()["since_last_shift"]  # seeded telemetry may already have sales here
    _sale(db, first, 318.50, at_sql="now() - interval '5 minutes'")

    cur = get(core_client, T["op"], url).json()
    assert cur["shift"] is None
    gap = cur["since_last_shift"]
    assert gap["last_shift_id"] == first and gap["tx_count"] == before["tx_count"] + 1
    assert round(gap["amount"] - before["amount"], 2) == 318.5

    second = _open(core_client, T)
    detail = get(core_client, T["op"], f"/api/v1/shifts/{second}").json()
    gap = detail["gap_before"]
    assert gap["previous_shift_id"] == first and gap["handed_over"] is False
    assert gap["tx_count"] == before["tx_count"] + 1 and round(gap["amount"] - before["amount"], 2) == 318.5
    # the first shift ever has nothing before it
    assert get(core_client, T["op"], f"/api/v1/shifts/{first}").json()["gap_before"] is None


def test_non_cash_payments_reduce_the_expected_cash(core_client, T, db):
    sid = _open(core_client, T)
    _sale(db, sid, 796.25)
    # staff tagged the sale as mobile money in the app (migration 011): shown as a guide at close
    db.execute("UPDATE fms.pump_transactions SET payment_type = 'mobile_money' WHERE pts_id = 'TEST-SHIFT'")
    url = f"/api/v1/shifts/{sid}/close"
    # K 500 of the K 796.25 was paid by mobile money: K 296.25 cash balances, no note needed
    body = {"cash_declared": 296.25, "mobile_money_declared": 500, "card_declared": 0, "approval": BY_PASSWORD}
    r = send(core_client, T["op"], "POST", url, body)
    assert r.status_code == 200, (r.content, _diag(db, sid))
    done = r.json()
    pay = done["summary"]["payments"]
    assert pay == {
        "cash": 296.25,
        "mobile_money": 500,
        "card": 0,
        "total_declared": 796.25,
        "expected_cash": 296.25,
        "recorded_amount": 796.25,
        "difference": 0,
        "tagged": {"cash": 0, "mobile_money": 796.25, "card": 0, "tx_count": 1},
    }
    assert done["summary"]["cash_difference"] == 0
    assert done["mobile_money_declared"] == 500 and done["card_declared"] == 0
    # the history row carries the sales and the difference
    row = next(x for x in get(core_client, T["op"], f"/api/v1/stations/{ST['LUS']}/shifts").json() if x["id"] == sid)
    assert row["recorded_amount"] == 796.25 and row["cash_difference"] == 0 and row["mobile_money_declared"] == 500


def test_non_cash_counts_toward_the_note_rule(core_client, T, db):
    sid = _open(core_client, T)
    _sale(db, sid, 796.25)
    # card slips for more than was sold: over by K 203.75, so a note is required
    body = {"cash_declared": 0, "card_declared": 1000, "approval": BY_PASSWORD}
    r = send(core_client, T["op"], "POST", f"/api/v1/shifts/{sid}/close", body)
    assert r.status_code == 400 and r.json()["error"]["code"] == "note_required"
    assert "over by K 203.75" in r.json()["error"]["message"], (r.content, _diag(db, sid))


def test_shift_list_for_owner_reports(core_client, T, db):
    first = _open(core_client, T)
    assert (
        send(core_client, T["op"], "POST", f"/api/v1/shifts/{first}/close", {"cash_declared": 0, "approval": BY_PASSWORD}).status_code
        == 200
    )
    db.execute("UPDATE fms.shifts SET closed_at = now() - interval '10 minutes' WHERE id = $1", [first])
    url = f"/api/v1/stations/{ST['LUS']}/shifts"
    _sale(db, first, 318.50, at_sql="now() - interval '5 minutes'")
    second = _open(core_client, T)
    rows = get(core_client, T["owner"], url).json()  # owners read the same list
    by_id = {r["id"]: r for r in rows}
    assert by_id[second]["gap_tx_count"] >= 1 and by_id[second]["gap_amount"] >= 318.5
    assert by_id[second]["cash_difference"] is None  # still open
    assert by_id[first]["cash_note_threshold"] == 50 and by_id[first]["close_approval"] == "password"
    # business-date range on the opening time (Africa/Lusaka); dates taken from the shifts, which may
    # straddle midnight
    day = "SELECT to_char((opened_at AT TIME ZONE 'Africa/Lusaka')::date, 'YYYY-MM-DD') FROM fms.shifts WHERE id = $1"
    since, until = db.scalar(day, [first]), db.scalar(day, [second])
    assert {r["id"] for r in get(core_client, T["owner"], url + f"?from={since}&to={until}").json()} >= {first, second}
    assert get(core_client, T["owner"], url + "?from=2001-01-01&to=2001-01-02").json() == []


def test_shift_list_shows_tagged_payments_and_reprints(core_client, T, db):
    """Owners see how staff tagged the sales, next to what was declared, and the reprints."""
    sid = _open(core_client, T)
    db.execute("DELETE FROM fms.edge_commands WHERE station_id = $1 AND type = 'reprint'", [ST["LUS"]])
    for amount, pay in ((500, "mobile_money"), (200, "card"), (100, "cash"), (50, None)):
        _sale(db, sid, amount)
        db.execute(
            """UPDATE fms.pump_transactions SET payment_type = $1
                WHERE id = (SELECT id FROM fms.pump_transactions WHERE pts_id = 'TEST-SHIFT' ORDER BY id DESC LIMIT 1)""",
            [pay],
        )
    for n, status in ((1, "applied"), (2, "failed"), (3, "expired")):
        db.execute(
            """INSERT INTO fms.edge_commands (id, station_id, type, command, status)
               VALUES ($1, $2, 'reprint', '{}'::jsonb, $3)""",
            [f"rp-test-{n}", ST["LUS"], status],
        )
    row = next(r for r in get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/shifts").json() if r["id"] == sid)
    assert (row["tagged_mobile_money"], row["tagged_card"], row["tagged_cash"], row["tagged_tx_count"]) == (500, 200, 100, 3)
    assert (row["reprint_count"], row["reprint_failed"]) == (3, 2)
    db.execute("DELETE FROM fms.edge_commands WHERE id LIKE 'rp-test-%'")


def test_closing_with_tagged_non_cash_not_declared_alerts_the_owner(core_client, T, db):
    def close(sid, mm, card, cash):
        body = {"cash_declared": cash, "mobile_money_declared": mm, "card_declared": card, "approval": BY_PASSWORD, "notes": "test"}
        r = send(core_client, T["op"], "POST", f"/api/v1/shifts/{sid}/close", body)
        assert r.status_code == 200, r.content
        return r.json()

    def tag_last(pay):
        db.execute(
            """UPDATE fms.pump_transactions SET payment_type = $1
                WHERE id = (SELECT id FROM fms.pump_transactions WHERE pts_id = 'TEST-SHIFT' ORDER BY id DESC LIMIT 1)""",
            [pay],
        )

    # K 2,600 tagged as mobile money and K 300 as card; only K 2,100 mobile money and K 300 card declared
    sid = _open(core_client, T)
    _sale(db, sid, 2600)
    tag_last("mobile_money")
    _sale(db, sid, 300)
    tag_last("card")
    done = close(sid, 2100, 300, 500)
    aid = done["undeclared_alert_id"]
    alert = db.one("SELECT station_id, code, severity, device_type, device_no, message, data FROM fms.alerts WHERE id = $1", [aid])
    assert (alert["code"], alert["severity"], alert["device_type"], alert["device_no"]) == ("UndeclaredNonCash", "warning", "shift", sid)
    assert "mobile money K 500.00 (tagged K 2,600.00, declared K 2,100.00)" in alert["message"]
    assert "card" not in alert["data"]  # card was declared in full
    assert alert["data"]["mobile_money"] == {"tagged": 2600, "declared": 2100, "missing": 500}
    # the owner and managers are notified (email / SMS / push), although it is only a warning
    job = db.one("SELECT kind, payload FROM fms.jobs WHERE dedupe_key = $1", [f"notify:alert:{aid}"])
    assert job["kind"] == "notify" and job["payload"]["alert"]["code"] == "UndeclaredNonCash"
    # it shows in the owner's alerts
    alerts = get(core_client, T["owner"], f"/api/v1/alerts?station_id={ST['LUS']}&status=all").json()["items"]
    assert any(a["id"] == aid for a in alerts)

    # declared in full: no alert
    sid2 = _open(core_client, T)
    _sale(db, sid2, 400)
    tag_last("card")
    assert "undeclared_alert_id" not in close(sid2, 0, 400, 0)
    assert db.scalar("SELECT count(*) FROM fms.alerts WHERE code = 'UndeclaredNonCash' AND device_no = $1", [sid2]) == 0


def test_sales_by_attendant(core_client, T, db):
    """Takings per attendant (migration 014): tag holder first, then the named PTS-2 user."""
    st = ST["LUS"]
    db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'TEST-ATT'")
    db.execute("DELETE FROM fms.attendant_tags WHERE station_id = $1", [st])
    db.execute("DELETE FROM fms.pts_attendants WHERE station_id = $1", [st])
    db.execute(
        "INSERT INTO fms.attendant_tags (station_id, tag, payment_type, attendant_name) VALUES ($1, 'FOB-MARY', 'card', 'Mary Phiri')", [st]
    )
    db.execute("INSERT INTO fms.pts_attendants (station_id, pts_user_id, name) VALUES ($1, 7, 'John Banda')", [st])
    # (tag, pts_user_id, amount, payment_type)
    sales = [
        ("fob-mary", 7, 500, "card"),  # Mary's fob, presented at John's login: the fob decides
        (None, 7, 300, "mobile_money"),  # John
        ("", 7, 200, None),  # John, untagged
        (None, 9, 100, "cash"),  # PTS-2 user 9 has no name yet
        (None, None, 50, None),  # nobody reported
    ]
    for n, (tag, uid, amount, pay) in enumerate(sales, start=1):
        db.execute(
            """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                                   tank_no, ended_at, volume_l, price, amount, tag, pts_user_id, payment_type)
               VALUES ($1, 'TEST-ATT', $2, 1, 1, 1, 'PETROL', 1, now() - make_interval(mins => $2), $3 / 31.85, 31.85, $3, $4, $5, $6)""",
            [st, n, amount, tag, uid, pay],
        )
    # yesterday..today, so sales a few minutes old still count just after midnight (Lusaka)
    days = db.one(
        """SELECT to_char((now() AT TIME ZONE 'Africa/Lusaka')::date - 1, 'YYYY-MM-DD') AS a,
                  to_char((now() AT TIME ZONE 'Africa/Lusaka')::date, 'YYYY-MM-DD') AS b"""
    )
    rows = get(core_client, T["owner"], f"/api/v1/stations/{st}/attendants?from={days['a']}&to={days['b']}").json()
    by = {r["attendant"]: r for r in rows}
    # other sales today (seeded telemetry) are by PTS-2 user / unidentified too; check ours by name and by difference
    assert by["Mary Phiri"]["tx_count"] == 1 and by["Mary Phiri"]["tagged_card"] == 500 and by["Mary Phiri"]["named"] is True
    john = by["John Banda"]
    assert (john["tx_count"], john["amount"], john["tagged_mobile_money"], john["untagged"]) == (2, 500, 300, 200)
    assert by["PTS-2 user 9"]["tagged_cash"] >= 100 and by["PTS-2 user 9"]["named"] is False
    assert "Unidentified" in by
    # a past range has none of these
    assert get(core_client, T["owner"], f"/api/v1/stations/{st}/attendants?from=2001-01-01&to=2001-01-02").json() == []
    # out of scope
    assert get(core_client, T["owner"], f"/api/v1/stations/{ST['COP']}/attendants").status_code == 404
    db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'TEST-ATT'")
