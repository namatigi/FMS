"""Opening meter readings per nozzle (PUT/GET /stations/:id/nozzle-baselines)."""

from __future__ import annotations

import pytest
from conftest import ST
from helpers import get, seed_telemetry, send, tokens


@pytest.fixture(scope="module")
def T():
    seed_telemetry()
    return tokens()


def test_opening_meter_readings_record_and_list(core_client, T, db):
    lus, url = ST["LUS"], f"/api/v1/stations/{ST['LUS']}/nozzle-baselines"
    db.execute("DELETE FROM fms.nozzle_baselines WHERE station_id = $1", [lus])
    try:
        rows = get(core_client, T["manager"], url).json()
        assert rows and all(r["total_volume_l"] is None for r in rows), "every configured nozzle, none recorded"
        p, n = rows[0]["pump_no"], rows[0]["nozzle_no"]

        body = {"readings": [{"pump_no": p, "nozzle_no": n, "total_volume_l": 123456.789, "note": "commissioning"}]}
        r = send(core_client, T["manager"], "PUT", url, body)
        assert r.status_code == 200, r.content
        got = next(x for x in r.json() if (x["pump_no"], x["nozzle_no"]) == (p, n))
        assert float(got["total_volume_l"]) == 123456.789 and got["read_at"] and got["recorded_by_name"]

        bad = send(core_client, T["manager"], "PUT", url, {"readings": [{"pump_no": 99, "nozzle_no": 9, "total_volume_l": 1}]})
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "unknown_nozzle"
        dup = {"readings": [body["readings"][0], body["readings"][0]]}
        assert send(core_client, T["manager"], "PUT", url, dup).status_code == 400
        assert send(core_client, T["zra"], "PUT", url, body).status_code == 403
        assert get(core_client, T["manager"], f"/api/v1/stations/{ST['CEN']}/nozzle-baselines").status_code == 404
    finally:
        db.execute("DELETE FROM fms.nozzle_baselines WHERE station_id = $1", [lus])
