"""Tank alarms close when a later reading shows they are over (probe flags gone, stock back above the reorder level)."""

from __future__ import annotations

import datetime as dt
import json

from fms_cloud.common.crypto import hmac_sha256_hex

from .ingest_helpers import PTS_URL, create_fixture_station, now_utc, post, pts_local

SECRET = "tank-alarm-test-secret"
T0 = (now_utc() - dt.timedelta(hours=6)).replace(microsecond=0)


def reading(minutes: int, volume: float, alarms: list[str] | None, tank: int = 1) -> dict:
    d = {
        "DateTime": pts_local(T0 + dt.timedelta(minutes=minutes)),
        "Tank": tank,
        "FuelGradeId": tank,
        "Status": "OK",
        "ProductHeight": round(volume / 12, 1),
        "WaterHeight": 5,
        "Temperature": 24.0,
        "ProductVolume": volume,
        "ProductUllage": 30000 - volume,
        "ProductTCVolume": volume,
        "ProductDensity": 740,
    }
    if alarms is not None:  # None: a reading that does not report its alarm list at all
        d["Alarms"] = alarms
    return d


def upload(client, station, *readings: dict) -> None:
    packets = [{"Id": i + 1, "Type": "UploadTankMeasurement", "Data": r} for i, r in enumerate(readings)]
    raw = json.dumps({"Protocol": "jsonPTS", "PtsId": station.ptsId, "Packets": packets})
    r = post(client, PTS_URL, raw, headers={"x-pts-signature": hmac_sha256_hex(SECRET, raw)})
    assert r.status_code == 200 and all(p["Error"] is False for p in r.json()["Packets"]), r.content


def alerts(db, station) -> list[tuple[str, int, int | None]]:
    """(code, minutes after T0 raised, minutes after T0 resolved or None) for the station's tank alerts."""
    rows = db.query(
        "SELECT code, occurred_at, resolved_at FROM fms.alerts WHERE station_id = $1 AND device_type = 'tank' ORDER BY occurred_at, code",
        [station.stationId],
    )
    mins = lambda t: None if t is None else round((t - T0).total_seconds() / 60)
    return [(r["code"], mins(r["occurred_at"]), mins(r["resolved_at"])) for r in rows]


def station(db):
    return create_fixture_station(db, mode="direct", hmac_secret=SECRET)


def test_a_probe_alarm_closes_when_a_reading_no_longer_has_it(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []), reading(10, 7000, ["HighWater"]))
    assert alerts(db, s) == [("HighWater", 10, None)]
    upload(ingest_client, s, reading(20, 6900, ["HighWater"]), reading(30, 6800, []))
    assert alerts(db, s) == [("HighWater", 10, 30)]


def test_escalation_closes_the_milder_alarm_and_a_delivery_closes_the_rest(ingest_client, db):
    s = station(db)
    # raised and cleared within one upload
    upload(
        ingest_client,
        s,
        reading(0, 7000, []),
        reading(10, 5500, ["LowProduct"]),
        reading(20, 2500, ["CriticalLowProduct"]),  # LowProduct gives way to CriticalLowProduct
        reading(40, 27000, []),  # the delivery
    )
    assert alerts(db, s) == [
        ("LowProduct", 10, 20),
        ("LowStock", 10, 40),  # below the 6 000 L reorder level until the delivery, all within the upload
        ("CriticalLowProduct", 20, 40),
    ]


def test_each_dip_below_the_reorder_level_in_one_upload_is_its_own_alert(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []))
    # a backlog after an outage: two dips, each followed by a delivery
    upload(
        ingest_client,
        s,
        reading(10, 5000, []),
        reading(20, 4000, []),  # still the same dip: no second alert
        reading(30, 25000, []),
        reading(40, 5800, []),
        reading(50, 24000, []),
    )
    assert alerts(db, s) == [("LowStock", 10, 30), ("LowStock", 40, 50)]


def test_readings_older_than_the_latest_raise_no_low_stock(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(30, 9000, []))
    upload(ingest_client, s, reading(10, 5000, []))  # late, out of order
    assert alerts(db, s) == []


def test_low_stock_closes_when_a_delivery_lifts_stock_above_the_reorder_level(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 7000, []))
    upload(ingest_client, s, reading(10, 5500, []))  # below the 6 000 L reorder level
    assert alerts(db, s) == [("LowStock", 10, None)]
    upload(ingest_client, s, reading(20, 5900, []))  # still below
    assert alerts(db, s) == [("LowStock", 10, None)]
    upload(ingest_client, s, reading(30, 26000, []))  # the delivery
    assert alerts(db, s) == [("LowStock", 10, 30)]


def test_a_reading_without_an_alarm_list_clears_no_probe_alarm(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []), reading(10, 8000, ["HighWater"]))
    upload(ingest_client, s, reading(20, 7900, None))  # says nothing about alarms
    assert alerts(db, s) == [("HighWater", 10, None)]


def test_other_tanks_are_untouched(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []), reading(10, 7000, ["HighWater"]))
    upload(ingest_client, s, reading(20, 9000, [], tank=2))  # tank 2 reports no alarms
    assert alerts(db, s) == [("HighWater", 10, None)]


def test_a_reading_without_an_alarm_list_does_not_raise_the_alarm_again(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []), reading(10, 8000, ["HighWater"]))
    upload(ingest_client, s, reading(20, 7900, None), reading(30, 7800, ["HighWater"]))  # silent, then still on
    assert alerts(db, s) == [("HighWater", 10, None)]  # one alert, not a second "onset"
    latest = db.scalar("SELECT alarms FROM fms.tank_latest WHERE station_id = $1 AND tank_no = 1", [s.stationId])
    assert latest == ["HighWater"]
    upload(ingest_client, s, reading(40, 7700, None))  # silent again: the tank page keeps showing the alarm
    assert db.scalar("SELECT alarms FROM fms.tank_latest WHERE station_id = $1 AND tank_no = 1", [s.stationId]) == ["HighWater"]


def test_a_late_reading_does_not_close_an_alarm_that_is_still_on(ingest_client, db):
    s = station(db)
    upload(ingest_client, s, reading(0, 9000, []), reading(10, 8000, ["HighWater"]), reading(30, 7900, ["HighWater"]))
    upload(ingest_client, s, reading(20, 7950, []))  # arrives late, older than the latest (still alarmed) reading
    assert alerts(db, s) == [("HighWater", 10, None)]
