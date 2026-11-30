"""Which VSDC device the worker signs through: the station's own (017_station_vsdc.sql), then
ZRA_VSDC_DEVICES, then ZRA_VSDC_URL / ZRA_DEVICE_SERIAL."""

from __future__ import annotations

import dataclasses

import pytest

from fms_cloud.fiscal.app import fiscal_client_factory
from fms_cloud.fiscal.core import JobError

from .conftest import CEN


@pytest.fixture
def station_device(db):
    db.execute("DELETE FROM fms.station_vsdc WHERE station_id = $1", [CEN])
    yield
    db.execute("DELETE FROM fms.station_vsdc WHERE station_id = $1", [CEN])


def test_station_device_wins_and_changes_apply_without_restart(cfg, db, station_device):
    zra = dataclasses.replace(cfg.zra, devices={"1000000001:001": {"baseUrl": "http://env-device:1", "deviceSerial": "ENV-1"}})
    get = fiscal_client_factory(dataclasses.replace(cfg, zra=zra), db=db)

    env = get("1000000001", "001", CEN)
    assert env.base_url == "http://env-device:1", "no station row: ZRA_VSDC_DEVICES"
    assert get("1000000002", "001", CEN).base_url == cfg.zra.default_base_url, "then the default"

    db.execute(
        "INSERT INTO fms.station_vsdc (station_id, base_url, device_serial, cmc_key) VALUES ($1, 'http://station-device:2', 'ST-1', 'k')",
        [CEN],
    )
    own = get("1000000001", "001", CEN)
    assert own.base_url == "http://station-device:2" and own.device_serial == "ST-1"
    assert get("1000000001", "001", CEN) is own, "cached while unchanged"

    db.execute("UPDATE fms.station_vsdc SET base_url = 'http://station-device:3' WHERE station_id = $1", [CEN])
    assert get("1000000001", "001", CEN).base_url == "http://station-device:3", "read on every call"
    assert get("1000000001", "001").base_url == "http://env-device:1", "no station id: environment only"


def test_no_device_anywhere_is_a_permanent_error(cfg, db, station_device):
    get = fiscal_client_factory(dataclasses.replace(cfg, zra=dataclasses.replace(cfg.zra, default_base_url=None, devices={})), db=db)
    with pytest.raises(JobError, match="No VSDC configured") as e:
        get("1000000001", "001", CEN)
    assert not e.value.retryable
