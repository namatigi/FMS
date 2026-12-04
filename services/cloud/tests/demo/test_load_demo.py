"""fms_load_demo: the staging demo stations, controllers and accounts (fms_cloud/core/demo/zambia.json).

In its own folder: the demo stations would change the station counts the core tests assert.
"""

from __future__ import annotations

import datetime as dt
import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from fms_cloud.common.crypto import hmac_sha256_hex
from fms_cloud.core.management.commands.fms_load_demo import DATA

DOC = json.loads(DATA.read_text(encoding="utf-8"))
SECRET = "test-demo-pts-secret-0123456789"
PASSWORD = "Demo-Pass-2026"


GATEWAY_KEY = "test-demo-gateway-key-0123456789"


def load(monkeypatch, password: str | None = PASSWORD, secret: str = SECRET, gateway_key: str | None = GATEWAY_KEY) -> str:
    monkeypatch.setenv("FMS_DEMO_PTS_SECRET", secret)
    if gateway_key is None:
        monkeypatch.delenv("FMS_DEMO_GATEWAY_KEY", raising=False)
    else:
        monkeypatch.setenv("FMS_DEMO_GATEWAY_KEY", gateway_key)
    if password is None:
        monkeypatch.delenv("FMS_DEMO_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("FMS_DEMO_PASSWORD", password)
    out = io.StringIO()
    call_command("fms_load_demo", stdout=out)
    return out.getvalue()


# --------------------------------------------------------------------------- the data file


def test_the_data_file_is_consistent():
    st = DOC["stations"]
    assert len({s["code"] for s in st}) == len({s["pts_id"] for s in st}) == len({s["name"] for s in st}) == len(st) >= 30
    assert {s["province_id"] for s in st} == set(range(1, 11)), "every province has demo stations"
    for s in st:
        assert -18.1 < s["latitude"] < -8.2 and 21.9 < s["longitude"] < 33.8, s["code"]  # inside Zambia
        assert len(s["pts_id"]) == 24 and int(s["pts_id"], 16) >= 0
        assert [g["id"] for g in s["grades"]] == [t["gradeId"] for t in s["tanks_config"]] == [1, 2]
    companies = {c["id"] for c in DOC["companies"]}
    assert {s["company_id"] for s in st} == companies
    roles = {u["role"] for u in DOC["users"]}
    assert roles == {"owner", "manager", "operator", "erb_national", "erb_provincial", "zra_auditor"}
    codes = {s["code"] for s in st}
    for u in DOC["users"]:
        assert u["email"].endswith("@demo.example")  # a reserved domain: no real mailbox gets demo mail
        if u["role"] == "operator":
            assert len(u["stations"]) == 1
        assert set(u.get("stations", [])) <= codes
    assert "OpenStreetMap" in DOC["source"] and "ODbL" in DOC["source"]
    edge = [s for s in st if s.get("connection_mode") == "edge"]
    assert len(edge) == 1 and edge[0]["gateway_code"].startswith("GW-") and edge[0]["url"].endswith("/jsonPTS")
    assert st[-1] is edge[0], "added last: codes and PTS ids follow the order, and staging has the others"


# --------------------------------------------------------------------------- loading


def test_needs_a_controller_secret(monkeypatch, db):
    with pytest.raises(CommandError, match="FMS_DEMO_PTS_SECRET"):
        load(monkeypatch, secret="short")
    assert db.scalar("SELECT count(*)::int FROM fms.stations WHERE code = $1", [DOC["stations"][0]["code"]]) == 0


def test_without_a_password_it_loads_stations_but_no_accounts(monkeypatch, db):
    out = load(monkeypatch, password=None)
    assert f"{len(DOC['stations'])} station(s)" in out and "demo accounts skipped" in out
    assert db.scalar("SELECT count(*)::int FROM fms.users WHERE email LIKE '%@demo.example'") == 0


def test_loads_stations_wired_like_the_simulator(monkeypatch, db):
    load(monkeypatch)
    for s in DOC["stations"]:
        row = db.one(
            """SELECT st.id, st.connection_mode, c.hmac_secret,
                      (SELECT count(*)::int FROM fms.nozzles n WHERE n.station_id = st.id) AS nozzles,
                      (SELECT count(*)::int FROM fms.tanks t WHERE t.station_id = st.id) AS tanks
                 FROM fms.stations st JOIN fms.controllers c ON c.station_id = st.id AND c.pts_id = $2
                WHERE st.code = $1""",
            [s["code"], s["pts_id"]],
        )
        assert row["connection_mode"] == s.get("connection_mode", "direct") and row["hmac_secret"] == SECRET
        assert (row["tanks"], row["nozzles"]) == (2, 2 * s["pumps"])
    # nozzle n on every pump is grade n, from that grade's tank (the simulator's wiring)
    s = DOC["stations"][0]
    wiring = db.query(
        """SELECT n.pump_no, n.nozzle_no, fg.pts_grade_id, t.tank_no, fg.price::float AS price
             FROM fms.nozzles n JOIN fms.fuel_grades fg ON fg.id = n.fuel_grade_id JOIN fms.tanks t ON t.id = n.tank_id
             JOIN fms.stations st ON st.id = n.station_id WHERE st.code = $1 ORDER BY 1, 2""",
        [s["code"]],
    )
    assert all(w["nozzle_no"] == w["pts_grade_id"] == w["tank_no"] for w in wiring)
    assert {w["price"] for w in wiring} == {g["price"] for g in s["grades"]}
    assert (
        db.scalar("SELECT count(*)::int FROM fms.price_changes WHERE kind = 'erb_cap' AND effective_at = '2026-11-01T00:00:00+02:00'") >= 3
    )


def test_one_account_per_role_scoped_like_the_portal(monkeypatch, db, login, core_client):
    load(monkeypatch)
    users = {u["email"]: u for u in DOC["users"]}
    assert db.scalar("SELECT count(*)::int FROM fms.users WHERE email LIKE '%@demo.example'") == len(users)

    op = next(u for u in DOC["users"] if u["role"] == "operator")
    token = login(op["email"], PASSWORD)
    seen = core_client.get("/api/v1/stations", HTTP_AUTHORIZATION=f"Bearer {token}").json()["items"]
    assert [x["code"] for x in seen] == op["stations"]  # an operator sees only their station

    erb = login("erb.copperbelt@demo.example", PASSWORD)
    me = core_client.get("/api/v1/me", HTTP_AUTHORIZATION=f"Bearer {erb}").json()
    assert me["role"] == "erb_provincial"
    assert db.scalar("SELECT province_id FROM fms.users WHERE email = 'erb.copperbelt@demo.example'") == 2


def test_running_again_changes_nothing_and_keeps_passwords(monkeypatch, db, login):
    load(monkeypatch)
    before = db.scalar("SELECT count(*)::int FROM fms.nozzles")
    out = load(monkeypatch, password="Another-Pass-2026")
    assert "0 station(s), 0 company(ies), 0 ERB cap(s) and 0 account(s) added" in out
    assert db.scalar("SELECT count(*)::int FROM fms.nozzles") == before
    login("zra.auditor@demo.example", PASSWORD)  # the first password still works


def test_a_demo_controller_upload_is_accepted(monkeypatch, db, ingest_client):
    load(monkeypatch)
    s = DOC["stations"][-1]
    local = (dt.datetime.now(dt.UTC) + dt.timedelta(hours=2)).replace(microsecond=0)
    packet = {
        "Id": 1,
        "Type": "UploadPumpTransaction",
        "Data": {
            "Pump": s["pumps"],
            "Nozzle": 2,
            "FuelGradeId": 2,
            "FuelGradeName": "Diesel LSD",
            "Transaction": 4242,
            "DateTimeStart": (local - dt.timedelta(minutes=1)).isoformat()[:19],
            "DateTime": local.isoformat()[:19],
            "Volume": 40,
            "TCVolume": 39.8,
            "Price": s["grades"][1]["price"],
            "Amount": round(40 * s["grades"][1]["price"], 2),
            "TotalVolume": 123456.7,
            "TotalAmount": 3700000.5,
            "UserId": 1,
            "Tag": "",
        },
    }
    raw = json.dumps({"Protocol": "jsonPTS", "PtsId": s["pts_id"], "Packets": [packet]})
    r = ingest_client.generic(
        "POST", "/ingest/pts", raw, content_type="application/json", headers={"x-pts-signature": hmac_sha256_hex(SECRET, raw)}
    )
    assert r.status_code == 200 and r.json()["Packets"][0]["Error"] is False, r.content
    row = db.one(
        """SELECT pt.product_code, pt.tank_no FROM fms.pump_transactions pt JOIN fms.stations st ON st.id = pt.station_id
            WHERE st.code = $1 AND pt.pts_transaction_no = 4242""",
        [s["code"]],
    )
    assert row == {"product_code": "DIESEL", "tank_no": 2}


# --------------------------------------------------------------------------- the edge-mode station

EDGE = next(s for s in DOC["stations"] if s.get("connection_mode") == "edge")


def test_without_a_gateway_key_the_edge_station_has_no_gateway(monkeypatch, db):
    out = load(monkeypatch, gateway_key=None)
    assert "edge gateways skipped" in out
    assert db.scalar("SELECT connection_mode FROM fms.stations WHERE code = $1", [EDGE["code"]]) == "edge"


def test_the_edge_gateway_registers_and_its_batches_are_accepted(monkeypatch, db, ingest_client):
    from ingest.ingest_helpers import EDGE_URL, Fixture, edge_batch, edge_headers, post, tank_measurement

    load(monkeypatch)
    sid = db.scalar("SELECT id FROM fms.stations WHERE code = $1", [EDGE["code"]])
    f = Fixture(stationId=str(sid), code=EDGE["code"], ptsId=EDGE["pts_id"], gw=EDGE["gateway_code"], gwKey=GATEWAY_KEY)
    r = post(
        ingest_client, EDGE_URL, edge_batch(f, [{"seq": 1, **tank_measurement(f.ptsId, product_volume_l=21000)}]), headers=edge_headers(f)
    )
    assert r.status_code == 200 and r.json()["accepted"] == [1], r.content
    assert db.scalar("SELECT product_volume_l::float FROM fms.tank_latest WHERE station_id = $1 AND tank_no = 1", [sid]) == 21000
    bad = post(ingest_client, EDGE_URL, edge_batch(f, []), headers={**edge_headers(f), "authorization": "Bearer wrong-key-0123456789"})
    assert bad.status_code == 401


def test_refuses_a_live_database(monkeypatch, db):
    # a station that is not in the demo file has sold fuel recently: a live system, never load the demo
    sid = db.scalar("SELECT id FROM fms.stations WHERE code = 'LUS-0001'")
    db.execute(
        """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code,
                                              tank_no, ended_at, volume_l, price, amount)
           VALUES ($1, 'LIVE-CHECK', 1, 1, 1, 1, 'PETROL', 1, now() - interval '1 day', 20, 31.85, 637)""",
        [sid],
    )
    try:
        with pytest.raises(CommandError, match="live system"):
            load(monkeypatch)
    finally:
        db.execute("DELETE FROM fms.pump_transactions WHERE pts_id = 'LIVE-CHECK'")
