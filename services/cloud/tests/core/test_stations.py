"""Port of the 'stations data' describe block of services/core-api/test/api.test.ts."""

from __future__ import annotations

import datetime as dt
import re
from urllib.parse import quote

import pytest
from conftest import ST
from helpers import get, seed_telemetry, send, tokens


@pytest.fixture(scope="module")
def T():
    seed_telemetry()
    return tokens()


def _ts(s: str) -> float:
    return dt.datetime.fromisoformat(s).timestamp()


def test_tanks_include_days_of_cover(core_client, T):
    r = get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/tanks")
    assert r.status_code == 200
    tanks = r.json()
    assert isinstance(tanks, list)
    t1 = next(t for t in tanks if t["tank_no"] == 1)
    assert t1["product_volume_l"] == 5000
    assert t1["fill_pct"] == 16.7
    assert t1["avg_daily_sales_l"] == 2000
    assert t1["days_of_cover"] == 2.5


def test_pumps_show_latest_totalisers_and_unconfigured_pumps(core_client, T, db):
    # Latest sale on pump 1 / nozzle 1 carries the totalisers; pump 9 is not in fms.nozzles.
    db.execute(
        """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                              tank_no, ended_at, volume_l, price, amount, total_volume_l, total_amount)
           VALUES ($1, 'TEST-PUMPS', 9001, 1, 1, 1, 'PETROL', 1, now(), 10, 31.85, 318.5, 123456.789, 3932098.65),
                  ($1, 'TEST-PUMPS', 9002, 9, 2, 2, 'DIESEL', 2, now() - interval '1 minute', 5, 29.95, 149.75, 777.5, 23286.13)""",
        [ST["LUS"]],
    )
    try:
        r = get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/pumps")
    finally:  # other tests in this module count the seeded sales exactly
        db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'TEST-PUMPS'")
    assert r.status_code == 200
    pumps = {p["pump_no"]: p for p in r.json()}
    assert {1, 2, 9} <= set(pumps)
    p1n1 = next(n for n in pumps[1]["nozzles"] if n["nozzle_no"] == 1)
    assert p1n1["total_volume_l"] == 123456.789 and p1n1["total_amount"] == 3932098.65
    assert p1n1["configured"] is True and p1n1["grade_name"] == "Unleaded Petrol" and p1n1["tank_no"] == 1
    assert pumps[1]["today_tx"] > 0 and pumps[1]["today_volume_l"] > 0
    assert pumps[9]["configured"] is False and pumps[9]["nozzles"][0]["total_volume_l"] == 777.5
    # scoped like every station route
    assert get(core_client, T["owner"], f"/api/v1/stations/{ST['SOU']}/pumps").status_code == 404


def test_pump_status_comes_from_the_latest_controller_status(core_client, T, db):
    status = '{"Pumps": [{"Pump": 1, "Status": "Offline"}, {"Pump": 2, "Status": "Filling"}]}'
    try:
        db.execute("UPDATE fms.controllers SET last_status = $2::jsonb, last_seen_at = now() WHERE station_id = $1", [ST["LUS"], status])
        pumps = {p["pump_no"]: p for p in get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/pumps").json()}
        assert pumps[1]["status"] == "offline" and pumps[2]["status"] == "filling"
        assert pumps[1]["status_at"] is not None
        # A controller that stopped reporting gives no live state.
        db.execute("UPDATE fms.controllers SET last_seen_at = now() - interval '10 minutes' WHERE station_id = $1", [ST["LUS"]])
        pumps = {p["pump_no"]: p for p in get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/pumps").json()}
        assert pumps[1]["status"] == "unknown" and pumps[1]["status_at"] is not None
    finally:
        db.execute("UPDATE fms.controllers SET last_status = NULL, last_seen_at = now() WHERE station_id = $1", [ST["LUS"]])


def test_transactions_keyset_pagination(core_client, T):
    seen: set[int] = set()
    cursor = None
    pages = 0
    last_ts = float("inf")
    while True:
        url = f"/api/v1/stations/{ST['LUS']}/transactions?limit=50" + (f"&cursor={cursor}" if cursor else "")
        b = get(core_client, T["manager"], url).json()
        for t in b["items"]:
            assert t["id"] not in seen, "duplicate row across pages"
            seen.add(t["id"])
            ts = _ts(t["ended_at"])
            assert ts <= last_ts, "not sorted desc"
            last_ts = ts
        cursor = b["next_cursor"]
        pages += 1
        if not (cursor and pages < 10):
            break
    assert pages == 3
    assert len(seen) == 120
    one = get(core_client, T["manager"], f"/api/v1/stations/{ST['LUS']}/transactions?pump_no=1&limit=500").json()
    assert len(one["items"]) == 60
    keys = ["id", "ended_at", "pump_no", "nozzle_no", "product_code", "volume_l", "price", "amount", "tag", "fiscal_status", "zra_rcpt_no"]
    assert len([k for k in one["items"][0] if k in keys]) == 11
    assert get(core_client, T["manager"], f"/api/v1/stations/{ST['LUS']}/transactions?cursor=bogus").status_code == 400


def test_sales_summary_groups(core_client, T):
    t = dt.datetime.now(dt.UTC) - dt.timedelta(hours=6)
    frm = t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"
    for g in ["hour", "day", "product", "pump"]:
        r = get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/sales/summary?group={g}&from={quote(frm, safe='')}")
        assert r.status_code == 200, r.content
        rows = r.json()
        assert sum(x["tx_count"] for x in rows) == 120, g
        if g == "pump":
            assert all(isinstance(x["pump_no"], int) for x in rows)
        if g == "day":
            assert re.match(r"^\d{4}-\d{2}-\d{2}$", rows[0]["bucket"])


def test_dashboard_overview(core_client, T, db):
    # The seeded sales are 1-120 minutes old: just after midnight (Lusaka) none is "today", so add one now.
    db.execute(
        """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                               tank_no, ended_at, volume_l, price, amount)
           VALUES ($1, 'TEST-CORE', 999001, 1, 1, 1, 'PETROL', 1, now(), 20, 31.85, 637)
           ON CONFLICT DO NOTHING""",
        [ST["LUS"]],
    )
    b = get(core_client, T["owner"], "/api/v1/dashboard/overview").json()
    assert b["stations_total"] == 2
    assert b["stations_online"] == 1
    assert b["stations_offline"] == 1
    assert b["sales_today"]["tx_count"] > 0 and b["sales_today"]["volume_l"] > 0
    assert any(t["station_id"] == ST["LUS"] and t["tank_no"] == 1 for t in b["low_stock_tanks"])
    assert next(p for p in b["by_product"] if p["product_code"] == "PETROL")["stock_l"] == 5000


def test_reconciliation_rows(core_client, T):
    b = get(core_client, T["owner"], f"/api/v1/stations/{ST['LUS']}/reconciliation").json()
    assert len(b["items"]) == 6


def test_station_fiscal_device_set_read_and_remove(core_client, T, db):
    lus, url = ST["LUS"], f"/api/v1/stations/{ST['LUS']}/fiscal-device"
    db.execute("DELETE FROM fms.station_vsdc WHERE station_id = $1", [lus])
    try:
        d = get(core_client, T["owner"], url).json()
        assert d["configured"] is False and d["source"] == "worker_environment" and d["branch_id"] and d["tpin"]

        body = {"base_url": "https://vsdc.lus.test:8080/", "device_serial": "DVC-LUS-1", "cmc_key": "secret-cmc"}
        assert send(core_client, T["owner"], "PUT", url, body).status_code == 403, "platform admin only"
        r = send(core_client, T["admin"], "PUT", url, body)
        assert r.status_code == 200, r.content
        d = r.json()
        assert d["configured"] and d["source"] == "station" and d["base_url"] == "https://vsdc.lus.test:8080"
        assert d["has_cmc_key"] is True and "cmc_key" not in d, "the key is never returned"
        assert "secret-cmc" not in get(core_client, T["owner"], url).content.decode()
        assert get(core_client, T["manager"], url).json()["device_serial"] == "DVC-LUS-1"

        # Omitted key: kept. null: removed.
        d = send(core_client, T["admin"], "PUT", url, {"base_url": "http://10.0.0.5:8080", "device_serial": "DVC-LUS-2"}).json()
        assert d["has_cmc_key"] is True and d["device_serial"] == "DVC-LUS-2"
        d = send(core_client, T["admin"], "PUT", url, {**body, "cmc_key": None}).json()
        assert d["has_cmc_key"] is False
        assert send(core_client, T["admin"], "PUT", url, {**body, "base_url": "ftp://x"}).status_code == 400
        audit = db.query("SELECT details FROM fms.audit_log WHERE action = 'station.fiscal_device_set' AND entity_id = $1", [lus])
        assert audit and all("secret-cmc" not in str(a["details"]) for a in audit)

        # Out of scope is 404; roles without fiscal access are 403.
        assert get(core_client, T["manager"], f"/api/v1/stations/{ST['CEN']}/fiscal-device").status_code == 404
        assert get(core_client, T["erbcop"], url).status_code == 403

        d = send(core_client, T["admin"], "DELETE", url).json()
        assert d["configured"] is False
    finally:
        db.execute("DELETE FROM fms.station_vsdc WHERE station_id = $1", [lus])
