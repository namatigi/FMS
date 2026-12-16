"""Station performance ranking: GET /api/v1/performance/stations (scoring and role scoping).

In a folder of its own: it rewrites the telemetry of the seed stations, and each test folder starts
from a fresh copy of the seeded database (tests/conftest.py), so it cannot disturb tests/core.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest
from conftest import ST

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
from helpers import get, tokens

from fms_cloud.common.db import primary as db
from fms_cloud.core.routes.performance import (
    WEIGHTS,
    band,
    composite,
    percentile_scores,
    rank,
    resolve_period,
)

URL = "/api/v1/performance/stations"
ALL = [ST["LUS"], ST["CEN"], ST["COP"], ST["SOU"]]


def _seed() -> None:
    """Deterministic data for the 4 demo stations.

    Current 7 days (per day)        previous 7 days    variance/day   uptime    fiscal / price
    LUS  Zambezi, Lusaka   3000 L   3000 L (0 %)       0 L (0 %)      100 %     10 signed
    CEN  Zambezi, Central  1000 L    500 L (+100 %)   50 L (5 %)      none      -
    COP  Copper, C/belt    2000 L   4000 L (-50 %)    10 L (0.5 %)    ~50 %     5 signed, 5 failed, 2 above cap
    SOU  Copper, Southern   500 L    none              no stock data  none      -
    """
    q = db.execute
    q("DELETE FROM fms.shifts WHERE station_id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.pump_transactions WHERE station_id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.daily_station_product WHERE station_id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.alerts WHERE station_id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.tank_deliveries WHERE station_id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.price_changes WHERE kind = 'station' OR (kind = 'erb_cap' AND created_by IS NOT NULL)")
    q("UPDATE fms.fuel_grades SET price = CASE pts_grade_id WHEN 1 THEN 31.85 ELSE 29.95 END")
    q("UPDATE fms.stations SET status = 'active' WHERE id = ANY($1::uuid[])", [ALL])
    q("DELETE FROM fms.station_uptime_hours WHERE station_id = ANY($1::uuid[])", [ALL])
    q(
        """INSERT INTO fms.daily_station_product (station_id, business_date, product_code, province_id, sales_volume_l, sales_amount,
                                                  tx_count, opening_stock_l, closing_stock_l, deliveries_l, variance_l, avg_price)
           SELECT st.id, (now() AT TIME ZONE 'Africa/Lusaka')::date - d, 'PETROL', st.province_id,
                  v.vol, v.vol * 31.85, 10, 20000, 20000 - v.vol - v.var, 0, v.var, 31.85
             FROM fms.stations st
             JOIN (VALUES ($1::uuid, 3000, 0::numeric, 3000), ($2::uuid, 1000, 50, 500), ($3::uuid, 2000, 10, 4000), ($4::uuid, 500, NULL, 0))
                  AS v(id, vol, var, prev_vol) ON v.id = st.id
             CROSS JOIN generate_series(0, 6) d""",
        ALL,
    )
    q(
        """INSERT INTO fms.daily_station_product (station_id, business_date, product_code, province_id, sales_volume_l, sales_amount, tx_count)
           SELECT st.id, (now() AT TIME ZONE 'Africa/Lusaka')::date - d, 'PETROL', st.province_id, v.prev_vol, v.prev_vol * 31.85, 10
             FROM fms.stations st
             JOIN (VALUES ($1::uuid, 3000), ($2::uuid, 500), ($3::uuid, 4000)) AS v(id, prev_vol) ON v.id = st.id
             CROSS JOIN generate_series(7, 13) d""",
        [ST["LUS"], ST["CEN"], ST["COP"]],
    )
    # 10 sales at LUS (all signed), 10 at COP (5 signed, 5 failed; 2 priced above the 32.15 cap).
    q(
        """INSERT INTO fms.pump_transactions (station_id, pts_id, pts_transaction_no, pump_no, nozzle_no, pts_grade_id, product_code, tank_no,
                                              ended_at, volume_l, price, amount, fiscal_status)
           SELECT $1::uuid, 'TEST-PERF', g, 1, 1, 1, 'PETROL', 1, now() - make_interval(mins => g * 5), 20, 31.85, 20 * 31.85, 'signed'
             FROM generate_series(1, 10) g
           UNION ALL
           SELECT $2::uuid, 'TEST-PERF', g, 1, 1, 1, 'PETROL', 1, now() - make_interval(mins => g * 5), 20,
                  CASE WHEN g <= 2 THEN 40 ELSE 31.85 END, 20 * CASE WHEN g <= 2 THEN 40 ELSE 31.85 END,
                  CASE WHEN g % 2 = 0 THEN 'signed' ELSE 'failed' END
             FROM generate_series(1, 10) g""",
        [ST["LUS"], ST["COP"]],
    )
    # LUS reported every hour of the last 8 days, COP every other hour.
    q(
        """INSERT INTO fms.station_uptime_hours (station_id, hour)
           SELECT $1::uuid, h FROM generate_series(date_trunc('hour', now() - interval '8 days'), now(), interval '1 hour') h
           UNION ALL
           SELECT $2::uuid, h FROM generate_series(date_trunc('hour', now() - interval '8 days'), now(), interval '2 hours') h
           ON CONFLICT DO NOTHING""",
        [ST["LUS"], ST["COP"]],
    )
    # One closed LUS shift: declared 1 % more than the recorded sales.
    q(
        """INSERT INTO fms.shifts (station_id, status, opened_at, closed_at, cash_declared)
           SELECT $1::uuid, 'closed', now() - interval '3 hours', now() - interval '1 second',
                  round((SELECT sum(amount) FROM fms.pump_transactions WHERE station_id = $1 AND pts_id = 'TEST-PERF') * 1.01, 2)""",
        [ST["LUS"]],
    )
    # A critical alert at CEN, an invoiced delivery at COP 1 % short.
    q(
        """INSERT INTO fms.alerts (station_id, occurred_at, device_type, device_no, code, severity, message)
           VALUES ($1, now() - interval '2 hours', 'tank', 1, 'TestLeak', 'critical', 'leak')""",
        [ST["CEN"]],
    )
    q(
        """INSERT INTO fms.tank_deliveries (station_id, tank_no, product_code, started_at, ended_at, start_volume_l, end_volume_l, invoiced_volume_l, supplier)
           VALUES ($1, 1, 'PETROL', now() - interval '1 day 1 hour', now() - interval '1 day', 4000, 13900, 10000, 'Test')""",
        [ST["COP"]],
    )


@pytest.fixture(scope="module")
def T():
    _seed()
    return tokens()


def _by_code(body: dict) -> dict[str, dict]:
    return {r["code"]: r for r in body["items"] if r["code"]}


# ------------------------------------------------------------------ pure scoring helpers


def test_percentile_scores_share_ties_and_skip_missing():
    s = percentile_scores({"a": 10, "b": 20, "c": 20, "d": 30, "e": None})
    assert s == {"a": 0.0, "b": 50.0, "c": 50.0, "d": 100.0, "e": None}
    assert percentile_scores({"only": 5}) == {"only": 100.0}
    assert percentile_scores({}) == {}


def test_band_and_composite():
    assert band(0, 2) == 100
    assert band(0.5, 2) == 75
    assert band(-1, 2) == 50  # a gain counts like a loss
    assert band(5, 2) == 0
    assert band(None, 2) is None
    # a missing metric is left out and the other weights scale up
    score, cov = composite({"a": 80, "b": None, "c": 40}, {"a": 0.5, "b": 0.25, "c": 0.25})
    assert score == pytest.approx((80 * 0.5 + 40 * 0.25) / 0.75)
    assert cov == 0.75
    assert composite({"a": None}, {"a": 1}) == (None, 0.0)


def test_weights_sum_to_one():
    for lens, w in WEIGHTS.items():
        assert sum(w.values()) == pytest.approx(1.0), lens


def test_resolve_period():
    today = dt.date(2026, 12, 16)
    p = resolve_period("7d", None, None, today)
    assert (p["from"], p["to"], p["days"]) == (dt.date(2026, 12, 10), today, 7)
    assert (p["prev_from"], p["prev_to"]) == (dt.date(2026, 12, 3), dt.date(2026, 12, 9))
    assert resolve_period("today", None, None, today)["prev_from"] == dt.date(2026, 12, 15)
    assert resolve_period("30d", None, None, today)["from"] == dt.date(2026, 11, 17)
    c = resolve_period("custom", "2026-12-01", "2026-12-31", today)  # clipped to today
    assert (c["from"], c["to"], c["days"]) == (dt.date(2026, 12, 1), today, 16)
    for args in [("custom", None, "2026-12-01"), ("custom", "2026-12-05", "2026-12-01"), ("custom", "2027-01-01", "2027-01-02")]:
        with pytest.raises(Exception, match="."):
            resolve_period(*args, today)
    with pytest.raises(Exception, match="366"):
        resolve_period("custom", "2025-01-01", "2026-12-01", today)


def test_rank_ties_and_missing_scores():
    rows = [{"score": 50, "_code": "B"}, {"score": None, "_code": "A"}, {"score": 90, "_code": "C"}, {"score": 50, "_code": "D"}]
    rank(rows)
    assert [(r["_code"], r["rank"]) for r in rows] == [("C", 1), ("B", 2), ("D", 2), ("A", 4)]


# ------------------------------------------------------------------ the endpoint


def test_erb_national_ranks_every_station(core_client, T):
    r = get(core_client, T["erb"], URL + "?period=7d")
    assert r.status_code == 200, r.content
    b = r.json()
    assert b["lens"] == "erb"
    assert b["period"]["days"] == 7
    assert b["total"] == 4
    assert {w["metric"] for w in b["weights"]} == {"sales_volume", "stock_accuracy", "uptime", "price_compliance"}
    assert all(m["key"] != "cash_accuracy" for m in b["metrics"])  # shift cash is not the regulator's
    st = _by_code(b)
    lus, cop, cen, sou = st["LUS-0001"], st["COP-0001"], st["CEN-0001"], st["SOU-0001"]
    # LUS: most litres, no variance, always online, no price breach
    assert lus["rank"] == 1 and b["top"][0]["code"] == "LUS-0001"
    assert lus["metrics"]["sales_volume_l"] == 21000
    assert lus["metrics"]["abs_variance_pct"] == 0
    assert lus["metrics"]["uptime_pct"] == 100
    assert lus["scores"] == {**lus["scores"], "sales_volume": 100, "stock_accuracy": 100, "uptime": 100, "price_compliance": 100}
    assert lus["score"] == 100
    # COP: 0.5 % variance -> 75, 2 of 10 sales (40 of 200 L) above the cap -> 80, ~50 % uptime
    assert cop["metrics"]["abs_variance_pct"] == 0.5
    assert cop["scores"]["stock_accuracy"] == 75
    assert cop["metrics"]["over_cap_volume_pct"] == 20 and cop["scores"]["price_compliance"] == 80
    assert 45 <= cop["metrics"]["uptime_pct"] <= 55
    assert cop["metrics"]["fiscal_failed"] == 5 and cop["metrics"]["fiscal_signed_pct"] == 50
    assert cop["metrics"]["growth_pct"] == -50
    assert cop["metrics"]["delivery_variance_pct"] == 1 and cop["scores"]["delivery_accuracy"] == 50
    # CEN: 5 % variance -> 0, no uptime history (left out of its score)
    assert cen["scores"]["stock_accuracy"] == 0
    assert cen["metrics"]["uptime_pct"] is None and cen["scores"]["uptime"] is None
    assert cen["metrics"]["growth_pct"] == 100
    assert cen["metrics"]["critical_alerts"] == 1
    assert cen["metrics"]["critical_alerts_per_kl"] == pytest.approx(1 / 7, abs=0.001)
    # SOU: no stock data, no previous sales
    assert sou["metrics"]["abs_variance_pct"] is None and sou["metrics"]["growth_pct"] is None
    assert [x["rank"] for x in b["items"]] == sorted(x["rank"] for x in b["items"])
    # top 3 and bottom never overlap
    assert [x["code"] for x in b["top"]] == [x["code"] for x in b["items"][:3]]
    assert [x["code"] for x in b["bottom"]] == [b["items"][3]["code"]]
    assert lus["province_name"] == "Lusaka" and lus["company_name"] == "Zambezi Petroleum Ltd"


def test_erb_national_filters(core_client, T):
    b = get(core_client, T["erb"], URL + "?province_id=2").json()
    assert [r["code"] for r in b["items"]] == ["COP-0001"] and b["scope"]["province_id"] == 2
    b = get(core_client, T["erb"], URL + "?company_id=22222222-2222-2222-2222-222222222222").json()
    assert sorted(r["code"] for r in b["items"]) == ["COP-0001", "SOU-0001"]
    assert b["scope"]["can_filter_company"] is True


def test_erb_provincial_sees_its_province_only(core_client, T):
    b = get(core_client, T["erbcop"], URL + "?province_id=5").json()
    assert [r["code"] for r in b["items"]] == ["COP-0001"]
    assert b["scope"] == {**b["scope"], "province_id": 2, "can_filter_province": False, "can_filter_company": False}
    assert b["lens"] == "erb"


def test_zra_ranks_by_fiscal_compliance_and_revenue(core_client, T):
    b = get(core_client, T["zra"], URL + "?lens=operator").json()
    assert b["lens"] == "zra"  # only the platform admin picks a lens
    assert {w["metric"]: w["weight"] for w in b["weights"]} == {"fiscal_compliance": 0.6, "revenue": 0.4}
    st = _by_code(b)
    assert b["total"] == 4
    assert st["LUS-0001"]["rank"] == 1
    assert st["LUS-0001"]["metrics"]["fiscal_signed_pct"] == 100
    assert "cash_diff_pct" not in st["LUS-0001"]["metrics"]
    # CEN has no sales to fiscalise: ranked on revenue alone (coverage 0.4)
    assert st["CEN-0001"]["scores"]["fiscal_compliance"] is None and st["CEN-0001"]["coverage"] == 0.4


def test_owner_ranks_company_stations_with_cash(core_client, T):
    b = get(core_client, T["owner"], URL + "?company_id=22222222-2222-2222-2222-222222222222").json()
    assert b["lens"] == "operator"
    assert sorted(r["code"] for r in b["items"]) == ["CEN-0001", "LUS-0001"]  # company filter is not the owner's
    assert b["scope"]["can_filter_company"] is False
    lus = _by_code(b)["LUS-0001"]
    assert lus["metrics"]["cash_diff_pct"] == pytest.approx(1, abs=0.01)
    assert lus["scores"]["cash_accuracy"] == pytest.approx(50, abs=1)
    assert lus["metrics"]["shifts_closed"] == 1
    assert any(m["key"] == "cash_accuracy" for m in b["metrics"])
    # CEN grew most (+100 %) but loses 5 % of stock: LUS still leads
    assert lus["rank"] == 1


def test_manager_ranked_against_company_with_others_masked(core_client, T):
    b = get(core_client, T["manager"], URL).json()
    assert b["total"] == 2
    own = [r for r in b["items"] if not r["masked"]]
    other = [r for r in b["items"] if r["masked"]]
    assert [r["code"] for r in own] == ["LUS-0001"]
    assert len(other) == 1
    o = other[0]
    assert o["station_id"] is None and o["code"] is None and o["name"] is None
    assert o["metrics"] == {} and o["scores"] == {}
    assert o["score"] is not None and o["rank"] in (1, 2)


def test_custom_period_and_validation(core_client, T):
    today = dt.date.fromisoformat(db.scalar("SELECT to_char(now() AT TIME ZONE 'Africa/Lusaka', 'YYYY-MM-DD')"))
    frm = (today - dt.timedelta(days=2)).isoformat()
    b = get(core_client, T["erb"], f"{URL}?period=custom&from={frm}&to={today.isoformat()}").json()
    assert b["period"]["days"] == 3
    assert _by_code(b)["LUS-0001"]["metrics"]["sales_volume_l"] == 9000
    assert get(core_client, T["erb"], URL + "?period=custom&from=2026-01-01").status_code == 400
    assert get(core_client, T["erb"], URL + "?period=week").status_code == 400
    assert get(core_client, T["erb"], URL + "?company_id=nope").status_code == 400
    assert get(core_client, T["erb"], URL + "?n=0").status_code == 400


def test_today_and_requires_login(core_client, T):
    b = get(core_client, T["owner"], URL + "?period=today&n=1").json()
    assert b["period"]["days"] == 1 and len(b["top"]) == 1 and len(b["bottom"]) == 1
    assert core_client.get(URL).status_code == 401


def test_admin_may_pick_a_lens(core_client, T):
    b = get(core_client, T["admin"], URL + "?lens=zra").json()
    assert b["lens"] == "zra" and b["total"] == 4


def test_uptime_hours_recorded_from_last_seen():
    db.execute("UPDATE fms.controllers SET last_seen_at = NULL WHERE station_id = $1", [ST["SOU"]])
    db.execute("DELETE FROM fms.station_uptime_hours WHERE station_id = $1", [ST["SOU"]])
    db.execute("UPDATE fms.controllers SET last_seen_at = now() WHERE station_id = $1", [ST["SOU"]])
    n = db.scalar(
        "SELECT count(*)::int FROM fms.station_uptime_hours WHERE station_id = $1 AND hour = date_trunc('hour', now())", [ST["SOU"]]
    )
    assert n == 1
    # A second report in the same hour adds nothing.
    db.execute("UPDATE fms.controllers SET last_seen_at = now() WHERE station_id = $1", [ST["SOU"]])
    assert db.scalar("SELECT count(*)::int FROM fms.station_uptime_hours WHERE station_id = $1", [ST["SOU"]]) == 1
