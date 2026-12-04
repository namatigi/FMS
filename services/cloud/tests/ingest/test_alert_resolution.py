"""Alerts the device clears itself (migration 021): a pump back online, an alarm reported Cleared."""

from __future__ import annotations

import datetime as dt
import json
import secrets

import pytest
from django.test import override_settings

from fms_cloud.common.crypto import hmac_sha256_hex, sign_jwt
from fms_cloud.core.config import config

from .ingest_helpers import PTS_URL, SEED, post, pts_local, random_recent

LUS = SEED["lus"]


def upload(client, *alerts: dict) -> None:
    packets = [{"Id": i + 1, "Type": "UploadAlertRecord", "Data": a} for i, a in enumerate(alerts)]
    raw = json.dumps({"Protocol": "jsonPTS", "PtsId": LUS["ptsId"], "Packets": packets})
    with override_settings(ROOT_URLCONF="fms_cloud.urls_ingest"):  # also when a test holds core_client too
        r = post(client, PTS_URL, raw, headers={"x-pts-signature": hmac_sha256_hex(LUS["secret"], raw)})
    assert r.status_code == 200 and all(p["Error"] is False for p in r.json()["Packets"]), r.content


def pump(no: int, online: bool, at: dt.datetime) -> dict:
    return {
        "DateTime": pts_local(at),
        "DeviceType": "Pump",
        "DeviceNumber": no,
        "Type": "PumpOnline" if online else "PumpOffline",
        "State": "Cleared" if online else "Active",
        "Message": f"Pump {no} {'online' if online else 'offline'}",
    }


@pytest.fixture
def pump_no():
    """A pump number no other test uses, so each test sees only its own alerts."""
    return 100 + secrets.randbelow(60000)


def state(db, no: int) -> list[tuple[str, str, dt.datetime | None]]:
    rows = db.query(
        """SELECT code, occurred_at, resolved_at FROM fms.alerts
            WHERE station_id = $1 AND device_type = 'pump' AND device_no = $2 ORDER BY occurred_at, code""",
        [LUS["stationId"], no],
    )
    return [(r["code"], r["occurred_at"], r["resolved_at"]) for r in rows]


def test_a_pump_back_online_resolves_its_offline_alert(ingest_client, db, pump_no):
    t1 = random_recent()
    t2 = t1 + dt.timedelta(minutes=4)
    upload(ingest_client, pump(pump_no, False, t1))
    assert state(db, pump_no) == [("PumpOffline", t1, None)]  # open until the pump comes back
    upload(ingest_client, pump(pump_no, True, t2))
    # both settled at the moment the pump came back: nothing for anyone to acknowledge
    assert state(db, pump_no) == [("PumpOffline", t1, t2), ("PumpOnline", t2, t2)]


def test_records_arriving_out_of_order_still_resolve(ingest_client, db, pump_no):
    t1 = random_recent()
    t2 = t1 + dt.timedelta(minutes=2)
    upload(ingest_client, pump(pump_no, True, t2))  # a backlog can deliver "online" first
    upload(ingest_client, pump(pump_no, False, t1))
    assert state(db, pump_no) == [("PumpOffline", t1, t2), ("PumpOnline", t2, t2)]


def test_a_later_outage_stays_open_and_other_pumps_are_untouched(ingest_client, db, pump_no):
    t1 = random_recent()
    t2, t3 = t1 + dt.timedelta(minutes=3), t1 + dt.timedelta(minutes=9)
    upload(ingest_client, pump(pump_no, False, t1), pump(pump_no + 1, False, t1))
    upload(ingest_client, pump(pump_no, True, t2), pump(pump_no, False, t3))
    assert state(db, pump_no) == [("PumpOffline", t1, t2), ("PumpOnline", t2, t2), ("PumpOffline", t3, None)]
    assert state(db, pump_no + 1) == [("PumpOffline", t1, None)]  # another pump coming back is not this one


def test_an_alarm_reported_cleared_resolves_the_same_alarm(ingest_client, db, pump_no):
    t1 = random_recent()
    t2 = t1 + dt.timedelta(minutes=30)
    alarm = {"DeviceType": "Pump", "DeviceNumber": pump_no, "Type": "PumpError", "Message": "Pump error"}
    upload(ingest_client, {**alarm, "DateTime": pts_local(t1), "State": "Active"})
    upload(ingest_client, {**alarm, "DateTime": pts_local(t2), "State": "Cleared"})
    assert state(db, pump_no) == [("PumpError", t1, t2), ("PumpError", t2, t2)]


def test_open_counts_and_lists_leave_out_what_the_device_cleared(ingest_client, core_client, db, pump_no):
    t1 = random_recent()
    upload(ingest_client, pump(pump_no, False, t1))
    upload(ingest_client, pump(pump_no, True, t1 + dt.timedelta(minutes=1)))
    upload(ingest_client, pump(pump_no + 1, False, t1))  # still down

    u = db.one("SELECT id, role, company_id, province_id, full_name FROM fms.users WHERE email = 'owner@zambezi.local'")
    token = sign_jwt(
        {"sub": u["id"], "role": u["role"], "company_id": u["company_id"], "province_id": u["province_id"], "name": u["full_name"]},
        config().jwt_secret,
        config().access_ttl_sec,
    )
    auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def ours(status: str) -> list[tuple[int, str, str]]:
        r = core_client.get(f"/api/v1/alerts?station_id={LUS['stationId']}&status={status}&limit=500", **auth)
        assert r.status_code == 200, r.content
        return sorted((a["device_no"], a["code"], a["status"]) for a in r.json()["items"] if a["device_no"] in (pump_no, pump_no + 1))

    assert ours("open") == [(pump_no + 1, "PumpOffline", "open")]
    assert ours("resolved") == [(pump_no, "PumpOffline", "resolved"), (pump_no, "PumpOnline", "resolved")]
    detail = core_client.get(f"/api/v1/stations/{LUS['stationId']}", **auth).json()
    still_open = db.scalar(
        "SELECT count(*)::int FROM fms.alerts WHERE station_id = $1 AND acknowledged_at IS NULL AND resolved_at IS NULL", [LUS["stationId"]]
    )
    assert detail["health"]["open_alerts"] == still_open


def test_a_cleared_critical_alarm_sends_no_critical_notification(ingest_client, db, pump_no):
    t1 = random_recent()
    alarm = {"DeviceType": "Pump", "DeviceNumber": pump_no, "Type": "PowerLoss", "Message": "power"}
    upload(ingest_client, {**alarm, "DateTime": pts_local(t1), "State": "Active"})
    upload(ingest_client, {**alarm, "DateTime": pts_local(t1 + dt.timedelta(minutes=2)), "State": "Cleared"})
    ids = [
        r["id"] for r in db.query("SELECT id FROM fms.alerts WHERE device_type = 'pump' AND device_no = $1 ORDER BY occurred_at", [pump_no])
    ]
    jobs = db.scalar(
        "SELECT count(*)::int FROM fms.jobs WHERE kind = 'notify' AND dedupe_key = ANY($1::text[])", [[f"notify:alert:{i}" for i in ids]]
    )
    assert jobs == 1, "the power loss is notified, its all-clear is not"


def test_the_worker_sweep_settles_a_pair_that_ingest_missed(db, pump_no):
    # Two batches stored at the same time cannot see each other's rows: here the pair is stored with
    # resolution skipped, as each batch would have seen it, and only the sweep's query settles it.
    t1 = random_recent()
    for code, at, st in (("PumpOffline", t1, "Active"), ("PumpOnline", t1 + dt.timedelta(minutes=1), "Cleared")):
        db.execute(
            """INSERT INTO fms.alerts (station_id, occurred_at, device_type, device_no, code, severity, message, data)
               VALUES ($1, $2, 'pump', $3, $4, 'warning', 'x', $5::jsonb)""",
            [LUS["stationId"], at, pump_no, code, json.dumps({"State": st})],
        )
    assert [r[2] for r in state(db, pump_no)] == [None, None]
    from types import SimpleNamespace

    from fms_cloud.fiscal.scheduler import Scheduler

    out = Scheduler.resolve_recent_alerts(SimpleNamespace(deps=SimpleNamespace(db=db)))  # what the 5-min sweep runs
    assert out["alerts_resolved"] >= 2
    assert [r[2] is not None for r in state(db, pump_no)] == [True, True]
