"""`daily_summary` job: who gets it, what it says, and that it waits for the day's rollups."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from fms_cloud.fiscal.core import JobError
from fms_cloud.fiscal.handlers.daily_summary import handle, kwacha, litres, summary_text

from .conftest import LUS
from .test_notify import MANAGER, Recorder

DATE = "2026-11-20"
TOKEN = "ExponentPushToken[summary-test-manager]"


@pytest.fixture
def wants_summary(q):
    """The station manager has the daily summary on and a phone registered."""
    me = "(SELECT id FROM fms.users WHERE email = $1)"
    q(f"DELETE FROM fms.notification_preferences WHERE user_id = {me}", [MANAGER])
    q(f"INSERT INTO fms.notification_preferences (user_id, daily_summary) SELECT {me}, true", [MANAGER])
    q(f"INSERT INTO fms.user_devices (token, user_id, platform) SELECT $2, {me}, 'android' ON CONFLICT DO NOTHING", [MANAGER, TOKEN])
    q(
        """INSERT INTO fms.daily_station_product (station_id, business_date, product_code, province_id, sales_volume_l, sales_amount,
                                                  tx_count, closing_stock_l, variance_l)
           SELECT $1, $2::date, p.code, s.province_id, v.vol, v.amt, v.n, v.stock, v.var
             FROM fms.stations s, (VALUES ('PETROL', 4000.4, 127412.75, 110, 18000.0, 12.6), ('DIESEL', 2500.0, 81250.0, 40, 9000.0, 0.0))
                  AS v(code, vol, amt, n, stock, var)
             JOIN fms.products p ON p.code = v.code
            WHERE s.id = $1""",
        [LUS, DATE],
    )
    q(
        """INSERT INTO fms.alerts (station_id, occurred_at, device_type, device_no, code, severity, message) VALUES
           ($1, '2026-11-20 10:00+02', 'tank', 1, 'SummaryTest', 'critical', 'x'),
           ($1, '2026-11-20 23:30+02', 'tank', 2, 'SummaryTest', 'warning', 'x'),
           ($1, '2026-11-21 00:30+02', 'tank', 3, 'SummaryTest', 'warning', 'next day: not counted')""",
        [LUS],
    )
    yield
    q("DELETE FROM fms.alerts WHERE code = 'SummaryTest'")
    q("DELETE FROM fms.user_devices WHERE token = $1", [TOKEN])
    q(f"DELETE FROM fms.notification_preferences WHERE user_id = {me}", [MANAGER])


def _run(app, q, notifiers: list[Any]) -> None:
    job = app.deps.queue.claim(["daily_summary"], 1, "test-worker-1")[0]
    handle(dataclasses.replace(app.worker._ctx(job), notifiers=notifiers))


def test_formats_litres_and_kwacha():
    assert litres(16123.6) == "16,124 L"
    assert kwacha(1234.5) == "K 1,234.50"
    assert kwacha(-12.5) == "-K 12.50"


def test_text_for_several_stations_lists_each():
    stations = [{"id": "a", "code": "A-1", "name": "Alpha"}, {"id": "b", "code": "B-1", "name": "Beta"}]
    rows = [
        {
            "station_id": "a",
            "product_code": "PETROL",
            "sales_volume_l": 100,
            "sales_amount": 3185,
            "tx_count": 4,
            "closing_stock_l": 900,
            "variance_l": -2,
        }
    ]
    s = summary_text(DATE, stations, rows, {"b": {"total": 1, "critical": 0}})
    assert s["subject"] == "FMS daily summary for 20 Nov: 100 L, K 3,185.00"
    assert "All your stations (2)" in s["text"]
    assert "Alpha (A-1)\n  PETROL: 100 L, K 3,185.00, 900 L in stock, 2 L over" in s["text"]
    assert "Beta (B-1)\n  No sales were recorded.\n  Alerts: 1" in s["text"]
    assert s["short_text"] == "20 Nov: 100 L sold, K 3,185.00 at 2 stations. 1 alert"


def test_many_stations_put_the_ones_needing_a_look_first():
    names = [15, 115, 5, 25, 35, 45, 55, 65]
    stations = [{"id": f"s{n}", "code": f"LUS-{n}", "name": f"Lusaka Station {n}"} for n in names]

    def row(n: int, variance: float) -> dict[str, Any]:
        return {
            "station_id": f"s{n}",
            "product_code": "PETROL",
            "sales_volume_l": 100,
            "sales_amount": 3185,
            "tx_count": 4,
            "closing_stock_l": 900,
            "variance_l": variance,
        }

    rows = [row(n, 0) for n in names if n != 65] + [row(115, 0)]
    rows[0] = row(15, 300)  # 300 L short
    rows[1] = row(115, -80)  # 80 L over
    alerts = {"s5": {"total": 3, "critical": 1}, "s25": {"total": 1, "critical": 0}}
    text = summary_text(DATE, stations, rows, alerts)["text"]

    attention = text.index("Needs attention (3: critical alerts or 50 L+ stock difference)")
    first, second, third = (text.index(f"Lusaka Station {n} (LUS-{n})\n  PETROL") for n in (5, 15, 115))
    assert attention < first < second < third, "critical alerts first, then the largest stock difference"
    other = text.index("Other stations")
    assert third < other
    one_liners = text[other:].split("\n")[1:6]
    assert one_liners == [
        "  Lusaka Station 25 (LUS-25): 100 L, K 3,185.00, 1 alert",
        "  Lusaka Station 35 (LUS-35): 100 L, K 3,185.00",
        "  Lusaka Station 45 (LUS-45): 100 L, K 3,185.00",
        "  Lusaka Station 55 (LUS-55): 100 L, K 3,185.00",
        "  Lusaka Station 65 (LUS-65): no sales",
    ], "the rest in natural order, one line each"


def test_scheduled_for_people_who_asked_and_sent_by_email_and_push(app, q, wants_summary):
    assert app.scheduler.schedule_daily(DATE)["summaries"] == 1
    assert app.scheduler.schedule_daily(DATE)["summaries"] == 0, "once per person per day"
    q("UPDATE fms.jobs SET status = 'done' WHERE kind = 'rollup'")  # rollups finished
    q("UPDATE fms.jobs SET run_at = now() WHERE kind = 'daily_summary'")
    rec = Recorder("email")
    _run(app, q, [rec])
    n = rec.sent[0]
    assert n.kind == "daily_summary"
    assert n.recipients == {"emails": [MANAGER], "phones": [], "push": [TOKEN]}, "only this person; no SMS"
    assert n.subject == "FMS daily summary for 20 Nov: 6,500 L, K 208,662.75"
    assert "Daily summary for Fri 20 Nov 2026" in n.text
    assert "Sales: 6,500 L, K 208,662.75 in 150 sales" in n.text
    assert "Alerts: 2 (1 critical)" in n.text, "the next day's alert is not counted"
    assert "PETROL: 18,000 L in stock, 13 L short" in n.text
    assert n.short_text.startswith("20 Nov: 6,500 L sold, K 208,662.75 at ")
    assert n.data == {"date": DATE}


def test_waits_for_the_days_rollups(app, q, wants_summary):
    app.scheduler.schedule_daily(DATE)
    q("UPDATE fms.jobs SET run_at = now() WHERE kind = 'daily_summary'")
    rec = Recorder("email")
    with pytest.raises(JobError, match="waiting for 1 rollup"):
        _run(app, q, [rec])
    assert rec.sent == []


def test_skipped_when_switched_off_after_scheduling(app, q, wants_summary):
    app.scheduler.schedule_daily(DATE)
    q("UPDATE fms.jobs SET status = 'done' WHERE kind = 'rollup'")
    q("UPDATE fms.jobs SET run_at = now() WHERE kind = 'daily_summary'")
    q("UPDATE fms.notification_preferences SET daily_summary = false")
    rec = Recorder("email")
    _run(app, q, [rec])
    assert rec.sent == []
