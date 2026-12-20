"""Station performance ranking (leaderboard) for owners, managers, ERB and ZRA.

GET /api/v1/performance/stations ranks the stations the caller may compare over a period
(today, 7 days, 30 days or a custom from/to) by a composite score. Every metric that feeds the
score is returned next to it, with the weights used, so the ranking can be explained.

Metrics (raw values per station, then a 0-100 metric score where 100 is best):

  sales_volume       litres sold (daily_station_product)              percentile rank in the cohort
  revenue            ZMW sold                                         percentile rank in the cohort
  growth             litres vs the previous period of equal length    percentile rank in the cohort
  stock_accuracy     sum |book variance| / litres sold, %             100 x (1 - pct / 2), 0 at 2 %+
  fiscal_compliance  sales signed by ZRA (or exempt), % of sales      the percentage itself
  uptime             clock hours the controller/gateway reported, %   the percentage itself
  price_compliance   litres sold above the ERB cap, %                 100 - pct; at most 50 while a
                                                                      pump price is above the cap now
  alert_load         critical alerts per 1,000 L sold                 100 x (1 - rate), 0 at 1 per kL+
  delivery_accuracy  sum |received - invoiced| / invoiced, %          100 x (1 - pct / 2), 0 at 2 %+
  cash_accuracy      sum |declared - recorded takings| / recorded, %  100 x (1 - pct / 2), 0 at 2 %+

The composite score is the weighted mean of the metric scores of the caller's lens (WEIGHTS). A
metric with no data for a station (no invoiced deliveries, no closed shifts, ...) is left out and
the remaining weights are scaled up, so a station is never punished for data it cannot have.

Who is compared (the cohort):
  owner           the stations of their company
  manager         the stations of their company; stations they do not manage are shown masked
                  (rank and score only, no name, code or metrics)
  erb_provincial  the stations of their province
  erb_national    every station (optional province / company filter)
  zra_auditor     every station (optional province / company filter)
  platform_admin  every station; may pick any lens
Only active stations are ranked.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from django.http import HttpRequest
from ninja import Query, Router, Schema
from pydantic import Field

from ...common.db import ro
from ...common.errors import bad_request
from ...common.sqlutil import Params, round_
from ..auth import require_user
from ..scope import Principal, station_scope
from .stations import CoerceInt, IsoDate, UuidStr

router = Router(tags=["performance"])

Lens = Literal["erb", "zra", "operator"]
Period = Literal["today", "7d", "30d", "custom"]

# Metric scores feeding each lens's composite score. Weights sum to 1.
WEIGHTS: dict[str, dict[str, float]] = {
    # ERB: is fuel flowing, is stock accounted for, is the station reporting, is the cap respected
    "erb": {"sales_volume": 0.30, "stock_accuracy": 0.25, "uptime": 0.20, "price_compliance": 0.25},
    # ZRA: are sales fiscalised, and how much revenue is at stake
    "zra": {"fiscal_compliance": 0.60, "revenue": 0.40},
    # Owners and managers: commercial performance and losses
    "operator": {"sales_volume": 0.20, "revenue": 0.15, "growth": 0.20, "stock_accuracy": 0.25, "cash_accuracy": 0.20},
}

METRICS: list[dict[str, str]] = [
    {"key": "sales_volume", "label": "Sales volume", "unit": "L", "scoring": "percentile rank within the compared stations"},
    {"key": "revenue", "label": "Revenue", "unit": "ZMW", "scoring": "percentile rank within the compared stations"},
    {"key": "growth", "label": "Growth", "unit": "%", "scoring": "percentile rank of litres vs the previous period of equal length"},
    {"key": "stock_accuracy", "label": "Stock accuracy", "unit": "%", "scoring": "100 at 0 % absolute book variance, 0 at 2 % or more"},
    {"key": "fiscal_compliance", "label": "Fiscal compliance", "unit": "%", "scoring": "share of sales signed by ZRA (or exempt)"},
    {"key": "uptime", "label": "Uptime", "unit": "%", "scoring": "share of clock hours the controller or gateway reported"},
    {
        "key": "price_compliance",
        "label": "Price compliance",
        "unit": "%",
        "scoring": "100 minus the % of litres sold above the ERB cap; at most 50 while a pump price is above the cap",
    },
    {
        "key": "alert_load",
        "label": "Alert load",
        "unit": "per 1,000 L",
        "scoring": "100 with no critical alerts, 0 at 1 per 1,000 L or more",
    },
    {
        "key": "delivery_accuracy",
        "label": "Delivery accuracy",
        "unit": "%",
        "scoring": "100 when received = invoiced, 0 at 2 % difference or more",
    },
    {
        "key": "cash_accuracy",
        "label": "Cash accuracy",
        "unit": "%",
        "scoring": "100 when declared takings = recorded sales, 0 at 2 % difference or more",
    },
]

# Shift cash is the station's own business: only owners, managers and the platform admin see it.
CASH_ROLES = ("owner", "manager", "platform_admin")
ALLOWED_ROLES = ("platform_admin", "owner", "manager", "erb_national", "erb_provincial", "zra_auditor")
MAX_DAYS = 366


class PerformanceQuery(Schema):
    period: Period = "7d"
    from_: IsoDate | None = Field(None, alias="from")
    to: IsoDate | None = None
    province_id: CoerceInt | None = Field(None, ge=1, le=99)
    company_id: UuidStr | None = None
    lens: Lens | None = None
    # Size of the top / bottom lists (the full ranking is always in `items`).
    n: CoerceInt = Field(3, ge=1, le=50)


# ------------------------------------------------------------------ pure helpers (unit tested)


def lens_for(role: str | None) -> Lens:
    if role in ("erb_national", "erb_provincial"):
        return "erb"
    if role == "zra_auditor":
        return "zra"
    return "operator"


def resolve_period(period: str, from_: str | None, to: str | None, today: dt.date) -> dict[str, Any]:
    """Business-date range of the period and of the previous period of the same length."""
    if period == "today":
        d_from = d_to = today
    elif period == "7d":
        d_from, d_to = today - dt.timedelta(days=6), today
    elif period == "30d":
        d_from, d_to = today - dt.timedelta(days=29), today
    else:
        if not from_ or not to:
            raise bad_request("from and to are required for period=custom", "validation_error")
        d_from, d_to = dt.date.fromisoformat(from_), dt.date.fromisoformat(to)
        if d_to < d_from:
            raise bad_request("to is before from", "validation_error")
        d_to = min(d_to, today)
        if d_from > d_to:
            raise bad_request("the period is in the future", "validation_error")
        if (d_to - d_from).days + 1 > MAX_DAYS:
            raise bad_request(f"the period is longer than {MAX_DAYS} days", "validation_error")
    days = (d_to - d_from).days + 1
    prev_to = d_from - dt.timedelta(days=1)
    prev_from = prev_to - dt.timedelta(days=days - 1)
    return {"key": period, "from": d_from, "to": d_to, "days": days, "prev_from": prev_from, "prev_to": prev_to}


def percentile_scores(values: dict[str, float | None]) -> dict[str, float | None]:
    """0-100 percentile rank of each value among the non-null ones (ties share their mean rank)."""
    present = sorted((v, k) for k, v in values.items() if v is not None)
    out: dict[str, float | None] = {k: None for k, v in values.items() if v is None}
    n = len(present)
    if n == 1:
        out[present[0][1]] = 100.0
        return out
    i = 0
    while i < n:
        j = i
        while j + 1 < n and present[j + 1][0] == present[i][0]:
            j += 1
        mean_rank = (i + j) / 2
        for k in range(i, j + 1):
            out[present[k][1]] = 100.0 * mean_rank / (n - 1)
        i = j + 1
    return out


def band(pct: float | None, zero_at: float) -> float | None:
    """100 at 0, falling linearly to 0 at `zero_at` and beyond."""
    if pct is None:
        return None
    return max(0.0, 100.0 * (1 - abs(pct) / zero_at))


def composite(scores: dict[str, float | None], weights: dict[str, float]) -> tuple[float | None, float]:
    """Weighted mean of the available metric scores, and the share of the weight that had data."""
    used = {k: w for k, w in weights.items() if scores.get(k) is not None}
    total = sum(used.values())
    if not total:
        return None, 0.0
    return sum(scores[k] * w for k, w in used.items()) / total, total  # type: ignore[operator]


def _pct(num: Any, den: Any) -> float | None:
    if num is None or not den:
        return None
    return 100.0 * float(num) / float(den)


def station_metrics(r: dict[str, Any], show_cash: bool) -> dict[str, Any]:
    """Raw metrics of one station row from the SQL below."""
    vol = float(r["vol"] or 0)
    prev = float(r["prev_vol"] or 0)
    critical = int(r["critical_alerts"] or 0)
    m: dict[str, Any] = {
        "sales_volume_l": round_(vol),
        "sales_amount": round_(r["amt"] or 0, 2),
        "tx_count": int(r["tx"] or 0),
        "prev_sales_volume_l": round_(prev),
        "growth_pct": round_(_pct(vol - prev, prev), 2) if prev > 0 else None,
        "abs_variance_pct": round_(_pct(r["abs_var"], r["var_base"]), 3),
        "fiscal_signed_pct": round_(_pct(r["fiscal_ok"], r["fiscal_n"]), 2),
        "fiscal_failed": int(r["fiscal_failed"] or 0),
        "fiscal_unsigned": int(r["fiscal_unsigned"] or 0),
        "uptime_pct": round_(min(100.0, _pct(r["seen_hours"], r["expected_hours"]) or 0), 1) if r["expected_hours"] else None,
        "over_cap_volume_pct": round_(_pct(r["over_cap_l"], r["tx_vol"]) if r["tx_vol"] else 0.0, 2),
        "price_violations_now": int(r["price_violations_now"] or 0),
        "critical_alerts": critical,
        "critical_alerts_per_kl": round_(critical / (vol / 1000), 3) if vol > 0 else None,
        "delivery_variance_pct": round_(_pct(r["delivery_dev"], r["delivery_inv"]), 2),
        "deliveries_checked": int(r["deliveries_checked"] or 0),
    }
    if show_cash:
        m["cash_diff_pct"] = round_(_pct(r["cash_diff"], r["cash_recorded"]), 2)
        m["cash_diff_abs"] = round_(r["cash_diff"], 2)
        m["shifts_closed"] = int(r["shifts_closed"] or 0)
    return m


def metric_scores(m: dict[str, Any], critical: int, vol: float) -> dict[str, float | None]:
    """0-100 scores of the absolute (non-percentile) metrics."""
    price = 100.0 - min(100.0, float(m["over_cap_volume_pct"] or 0))
    if m["price_violations_now"]:
        price = min(price, 50.0)
    if critical == 0:
        alert: float | None = 100.0
    elif vol <= 0:
        alert = 0.0
    else:
        alert = band(m["critical_alerts_per_kl"], 1.0)
    return {
        "stock_accuracy": band(m["abs_variance_pct"], 2.0),
        "fiscal_compliance": m["fiscal_signed_pct"],
        "uptime": m["uptime_pct"],
        "price_compliance": price,
        "alert_load": alert,
        "delivery_accuracy": band(m["delivery_variance_pct"], 2.0),
        "cash_accuracy": band(m.get("cash_diff_pct"), 2.0),
    }


def rank(rows: list[dict[str, Any]]) -> None:
    """Sort by score (best first, no score last) and number the rows 1..n (ties share a rank)."""
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r.get("_code") or ""))
    prev: float | None = None
    pos = 0
    for i, r in enumerate(rows, 1):
        s = None if r["score"] is None else round(r["score"], 1)
        if s is None or s != prev:
            pos = i
        r["rank"] = pos
        prev = s


# ------------------------------------------------------------------ cohort


def _cohort(pr: Principal, q: PerformanceQuery, p: Params) -> tuple[str, dict[str, Any]]:
    """SQL predicate over fms.stations s for the compared stations, and the scope it describes."""
    role = pr.role
    where = ["s.status = 'active'"]
    scope: dict[str, Any] = {"province_id": None, "company_id": None, "can_filter_province": True, "can_filter_company": False}
    if role == "manager" and pr.company_id:
        # Ranked against the whole company; stations the manager does not manage are masked.
        where.append(f"s.company_id = {p.add(pr.company_id)}")
        scope["company_id"] = pr.company_id
    else:
        where.append(station_scope(pr, p))
        if role == "owner":
            scope["company_id"] = pr.company_id
        if role == "erb_provincial":
            scope["province_id"] = pr.province_id
            scope["can_filter_province"] = False
    if role in ("erb_national", "zra_auditor", "platform_admin"):
        scope["can_filter_company"] = True
        if q.company_id:
            where.append(f"s.company_id = {p.add(q.company_id)}")
            scope["company_id"] = q.company_id
    if q.province_id is not None and scope["can_filter_province"]:
        where.append(f"s.province_id = {p.add(q.province_id)}")
        scope["province_id"] = q.province_id
    return " AND ".join(where), scope


def _sql(cohort: str, p: Params, per: dict[str, Any], show_cash: bool) -> str:
    d_from = p.add(per["from"])
    d_to = p.add(per["to"])
    prev_from = p.add(per["prev_from"])
    prev_to = p.add(per["prev_to"])
    tz = "'Africa/Lusaka'"
    ts_from = f"({d_from}::date::timestamp AT TIME ZONE {tz})"
    ts_to = f"least(now(), ({d_to}::date + 1)::timestamp AT TIME ZONE {tz})"
    if per["key"] == "today":
        # A part day is compared with yesterday up to the same time of day.
        prev = f"""prev AS (
       SELECT pt.station_id, sum(pt.volume_l) AS prev_vol
         FROM fms.pump_transactions pt JOIN cohort c ON c.id = pt.station_id
        WHERE pt.ended_at >= {ts_from} - interval '1 day' AND pt.ended_at < now() - interval '1 day'
        GROUP BY 1)"""
    else:
        prev = f"""prev AS (
       SELECT d.station_id, sum(d.sales_volume_l) AS prev_vol
         FROM fms.daily_station_product d JOIN cohort c ON c.id = d.station_id
        WHERE d.business_date BETWEEN {prev_from}::date AND {prev_to}::date
        GROUP BY 1)"""
    cash_cte = (
        f""",
     cash AS (
       SELECT sh.station_id, count(*)::int AS shifts_closed,
              sum(abs(coalesce(sh.cash_declared, 0) + coalesce(sh.mobile_money_declared, 0) + coalesce(sh.card_declared, 0) - rec.amount)) AS cash_diff,
              sum(rec.amount) AS cash_recorded
         FROM fms.shifts sh JOIN cohort c ON c.id = sh.station_id
         CROSS JOIN LATERAL (
              SELECT coalesce(sum(t.amount), 0) AS amount FROM fms.pump_transactions t
               WHERE t.station_id = sh.station_id AND t.ended_at > sh.opened_at AND t.ended_at <= sh.closed_at) rec
        WHERE sh.status = 'closed' AND sh.cash_declared IS NOT NULL
          AND sh.closed_at >= {ts_from} AND sh.closed_at < {ts_to}
        GROUP BY 1)"""
        if show_cash
        else ""
    )
    cash_cols = (
        "cash.shifts_closed, cash.cash_diff, cash.cash_recorded"
        if show_cash
        else "NULL::int AS shifts_closed, NULL::numeric AS cash_diff, NULL::numeric AS cash_recorded"
    )
    cash_join = "LEFT JOIN cash ON cash.station_id = c.id" if show_cash else ""
    return f"""
WITH cohort AS (
       SELECT s.id, s.code, s.name, s.province_id, pv.name AS province_name, s.company_id, co.name AS company_name
         FROM fms.stations s
         JOIN fms.provinces pv ON pv.id = s.province_id
         JOIN fms.companies co ON co.id = s.company_id
        WHERE {cohort}),
     sales AS (
       SELECT d.station_id, sum(d.sales_volume_l) AS vol, sum(d.sales_amount) AS amt, sum(d.tx_count) AS tx,
              sum(abs(d.variance_l)) FILTER (WHERE d.variance_l IS NOT NULL AND d.sales_volume_l > 0) AS abs_var,
              sum(d.sales_volume_l) FILTER (WHERE d.variance_l IS NOT NULL AND d.sales_volume_l > 0) AS var_base
         FROM fms.daily_station_product d JOIN cohort c ON c.id = d.station_id
        WHERE d.business_date BETWEEN {d_from}::date AND {d_to}::date
        GROUP BY 1),
     {prev},
     caps AS (
       -- The highest cap in force at any time in the period, per province and product: a sale is
       -- only counted above the cap when it was above every cap that applied during the period.
       SELECT pv.id AS province_id, pr.code AS product_code,
              greatest(
                (SELECT x.price FROM fms.price_changes x
                  WHERE x.kind = 'erb_cap' AND x.product_code = pr.code AND x.effective_at <= {ts_from}
                    AND (x.province_id = pv.id OR x.province_id IS NULL)
                  ORDER BY (x.province_id IS NULL), x.effective_at DESC, x.id DESC LIMIT 1),
                (SELECT max(x.price) FROM fms.price_changes x
                  WHERE x.kind = 'erb_cap' AND x.product_code = pr.code AND x.effective_at > {ts_from} AND x.effective_at <= now()
                    AND (x.province_id = pv.id OR x.province_id IS NULL))) AS cap
         FROM fms.provinces pv CROSS JOIN fms.products pr
        WHERE pv.id IN (SELECT province_id FROM cohort)),
     tx AS (
       SELECT pt.station_id,
              count(*) FILTER (WHERE NOT (pt.fiscal_status = 'pending' AND pt.ended_at >= now() - interval '1 hour')) AS fiscal_n,
              count(*) FILTER (WHERE pt.fiscal_status IN ('signed', 'exempt')) AS fiscal_ok,
              count(*) FILTER (WHERE pt.fiscal_status = 'failed') AS fiscal_failed,
              count(*) FILTER (WHERE pt.fiscal_status = 'pending' AND pt.ended_at < now() - interval '1 hour') AS fiscal_unsigned,
              coalesce(sum(pt.volume_l), 0) AS tx_vol,
              coalesce(sum(pt.volume_l) FILTER (WHERE caps.cap IS NOT NULL AND pt.price > caps.cap), 0) AS over_cap_l
         FROM fms.pump_transactions pt
         JOIN cohort c ON c.id = pt.station_id
         LEFT JOIN caps ON caps.province_id = c.province_id AND caps.product_code = pt.product_code
        WHERE pt.ended_at >= {ts_from} AND pt.ended_at < {ts_to}
        GROUP BY 1),
     now_caps AS (
       SELECT c.id AS station_id, count(*) AS price_violations_now
         FROM fms.fuel_grades g JOIN cohort c ON c.id = g.station_id
         JOIN LATERAL (
              SELECT x.price FROM fms.price_changes x
               WHERE x.kind = 'erb_cap' AND x.product_code = g.product_code AND x.effective_at <= now()
                 AND (x.province_id = c.province_id OR x.province_id IS NULL)
               ORDER BY (x.province_id IS NULL), x.effective_at DESC, x.id DESC LIMIT 1) cap ON g.price > cap.price
        GROUP BY 1),
     al AS (
       SELECT a.station_id, count(*) FILTER (WHERE a.severity = 'critical') AS critical_alerts
         FROM fms.alerts a JOIN cohort c ON c.id = a.station_id
        WHERE a.occurred_at >= {ts_from} AND a.occurred_at < {ts_to}
        GROUP BY 1),
     dl AS (
       SELECT td.station_id, count(*) AS deliveries_checked,
              sum(abs(td.received_volume_l - td.invoiced_volume_l)) AS delivery_dev, sum(td.invoiced_volume_l) AS delivery_inv
         FROM fms.tank_deliveries td JOIN cohort c ON c.id = td.station_id
        WHERE td.invoiced_volume_l IS NOT NULL AND td.invoiced_volume_l > 0
          AND td.ended_at >= {ts_from} AND td.ended_at < {ts_to}
        GROUP BY 1),
     up AS (
       -- Hours elapsed since the period start, or since the station's history starts if later.
       SELECT c.id AS station_id, first.hour AS first_hour,
              (SELECT count(*) FROM fms.station_uptime_hours u
                WHERE u.station_id = c.id AND u.hour >= date_trunc('hour', {ts_from}) AND u.hour < {ts_to}) AS seen_hours,
              CASE WHEN first.hour IS NULL THEN NULL ELSE
                ceil(extract(epoch FROM ({ts_to} - greatest(date_trunc('hour', {ts_from}), first.hour))) / 3600) END AS expected_hours
         FROM cohort c
         LEFT JOIN LATERAL (SELECT min(u.hour) AS hour FROM fms.station_uptime_hours u WHERE u.station_id = c.id) first ON true){cash_cte}
SELECT c.id AS station_id, c.code, c.name, c.province_id, c.province_name, c.company_id, c.company_name,
       sales.vol, sales.amt, sales.tx, sales.abs_var, sales.var_base, prev.prev_vol,
       tx.fiscal_n, tx.fiscal_ok, tx.fiscal_failed, tx.fiscal_unsigned, tx.tx_vol, tx.over_cap_l,
       now_caps.price_violations_now, al.critical_alerts,
       dl.deliveries_checked, dl.delivery_dev, dl.delivery_inv,
       up.seen_hours, CASE WHEN up.expected_hours > 0 THEN up.expected_hours END AS expected_hours,
       {cash_cols}
  FROM cohort c
  LEFT JOIN sales ON sales.station_id = c.id
  LEFT JOIN prev ON prev.station_id = c.id
  LEFT JOIN tx ON tx.station_id = c.id
  LEFT JOIN now_caps ON now_caps.station_id = c.id
  LEFT JOIN al ON al.station_id = c.id
  LEFT JOIN dl ON dl.station_id = c.id
  LEFT JOIN up ON up.station_id = c.id
  {cash_join}"""


def _today() -> dt.date:
    return dt.date.fromisoformat(str(ro().scalar("SELECT to_char(now() AT TIME ZONE 'Africa/Lusaka', 'YYYY-MM-DD')")))


# ------------------------------------------------------------------ route


@router.get("/performance/stations", summary="Rank stations by a composite performance score over a period")
def station_performance(request: HttpRequest, q: Query[PerformanceQuery]):
    pr = require_user(request, ALLOWED_ROLES)
    db = ro()
    lens: Lens = q.lens if (q.lens and pr.role == "platform_admin") else lens_for(pr.role)
    weights = WEIGHTS[lens]
    show_cash = pr.role in CASH_ROLES
    per = resolve_period(q.period, q.from_, q.to, _today())

    p = Params()
    cohort, scope = _cohort(pr, q, p)
    rows = db.query(_sql(cohort, p, per, show_cash), p.values)

    managed: set[str] | None = None
    if pr.role == "manager":
        managed = {
            r["station_id"]
            for r in db.query("SELECT station_id::text AS station_id FROM fms.user_station_access WHERE user_id = $1", [pr.id])
        }

    vols = {r["station_id"]: float(r["vol"] or 0) for r in rows}
    pct_volume = percentile_scores(dict(vols))
    pct_revenue = percentile_scores({r["station_id"]: float(r["amt"] or 0) for r in rows})
    growth_raw: dict[str, float | None] = {}
    items: list[dict[str, Any]] = []
    for r in rows:
        m = station_metrics(r, show_cash)
        growth_raw[r["station_id"]] = m["growth_pct"]
        items.append({"_row": r, "_m": m})
    pct_growth = percentile_scores(growth_raw)

    metric_keys = [x["key"] for x in METRICS if show_cash or x["key"] != "cash_accuracy"]
    for it in items:
        r, m = it.pop("_row"), it.pop("_m")
        sid = r["station_id"]
        sc = metric_scores(m, m["critical_alerts"], vols[sid])
        sc.update({"sales_volume": pct_volume[sid], "revenue": pct_revenue[sid], "growth": pct_growth[sid]})
        score, coverage = composite(sc, weights)
        masked = managed is not None and sid not in managed
        it.update(
            {
                "station_id": None if masked else sid,
                "code": None if masked else r["code"],
                "name": None if masked else r["name"],
                "province_id": None if masked else r["province_id"],
                "province_name": None if masked else r["province_name"],
                "company_id": r["company_id"],
                "company_name": r["company_name"],
                "masked": masked,
                "score": score,
                "coverage": round_(coverage, 2),
                "metrics": {} if masked else m,
                "scores": {} if masked else {k: round_(sc.get(k), 1) for k in metric_keys},
                "_code": r["code"],
            }
        )
    rank(items)
    for it in items:
        it.pop("_code", None)
        it["score"] = round_(it["score"], 1)

    total = len(items)
    n = min(q.n, total)
    # The bottom list never repeats a station of the top list (a cohort of 4 has top 3, bottom 1).
    bottom = items[max(n, total - n) :]
    return {
        "lens": lens,
        "period": {
            "key": per["key"],
            "from": per["from"].isoformat(),
            "to": per["to"].isoformat(),
            "days": per["days"],
            "previous_from": per["prev_from"].isoformat(),
            "previous_to": per["prev_to"].isoformat(),
        },
        "scope": scope,
        "weights": [{"metric": k, "weight": w} for k, w in weights.items()],
        "metrics": [x for x in METRICS if x["key"] in metric_keys],
        "total": total,
        "items": items,
        "top": items[:n],
        "bottom": bottom,
    }
