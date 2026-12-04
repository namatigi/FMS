"""`daily_summary`: the day's sales and stock, sent to one person who asked for it.
payload: {user_id, date: 'YYYY-MM-DD'}

The scheduler queues one job per owner / station manager with daily_summary switched on
(fms.notification_preferences) right after the day's rollups. The job waits (retryable) while
rollups for that person's stations are still pending, then sends by e-mail and, as one line, by
push. Not by SMS: a long message every day would be costly and is not urgent.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from ..core import JobError, num, req
from ..notifiers import Notification
from .base import HandlerContext, JobHandler
from .notify import deliver


def litres(v: float) -> str:
    return f"{v:,.0f} L"


def kwacha(v: float) -> str:
    return f"-K {-v:,.2f}" if v < 0 else f"K {v:,.2f}"


def long_date(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d:%a} {d.day} {d:%b %Y}"


def short_date(date: str) -> str:
    d = dt.date.fromisoformat(date)
    return f"{d.day} {d:%b}"


def summary_text(
    date: str, stations: list[dict[str, Any]], rows: list[dict[str, Any]], alerts: dict[str, dict[str, int]]
) -> dict[str, Any]:
    """Subject, e-mail body and push line for one person's stations on one day."""
    by_station: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_station.setdefault(r["station_id"], []).append(r)
    vol = sum(num(r["sales_volume_l"]) or 0 for r in rows)
    amt = sum(num(r["sales_amount"]) or 0 for r in rows)
    txs = sum(int(r["tx_count"] or 0) for r in rows)
    products: dict[str, list[float]] = {}
    for r in rows:
        p = products.setdefault(r["product_code"], [0.0, 0.0])
        p[0] += num(r["sales_volume_l"]) or 0
        p[1] += num(r["sales_amount"]) or 0
    n_alerts = sum(a["total"] for a in alerts.values())
    n_critical = sum(a["critical"] for a in alerts.values())
    where = stations[0]["name"] if len(stations) == 1 else f"{len(stations)} stations"

    lines = [f"Daily summary for {long_date(date)}", ""]
    lines.append(stations[0]["name"] + f" ({stations[0]['code']})" if len(stations) == 1 else f"All your stations ({len(stations)})")
    if rows:
        lines.append(f"  Sales: {litres(vol)}, {kwacha(amt)} in {txs:,} sales")
        lines += [f"  {code}: {litres(v)}, {kwacha(a)}" for code, (v, a) in sorted(products.items())]
    else:
        lines.append("  No sales were recorded.")
    lines.append(f"  Alerts: {n_alerts:,}" + (f" ({n_critical:,} critical)" if n_critical else ""))

    if 1 < len(stations) <= FULL_DETAIL_UP_TO:
        for s in sorted(stations, key=natural_key):
            lines += ["", f"{s['name']} ({s['code']})"]
            lines += _station_lines(by_station.get(s["id"], []), alerts.get(s["id"]))
    elif len(stations) > FULL_DETAIL_UP_TO:
        # Many stations: the ones that need a look first, in full; then one line for each of the rest.
        scored = [(s, _attention(by_station.get(s["id"], []), alerts.get(s["id"]))) for s in stations]
        flagged = sorted((x for x in scored if x[1] is not None), key=lambda x: x[1], reverse=True)
        shown = flagged[:ATTENTION_DETAIL_MAX]
        if shown:
            more = f", the {len(shown)} largest shown in full" if len(flagged) > len(shown) else ""
            lines += ["", f"Needs attention ({len(flagged)}: critical alerts or {litres(STOCK_DIFF_ATTENTION_L)}+ stock difference{more})"]
            for s, _ in shown:
                lines += ["", f"{s['name']} ({s['code']})"]
                lines += _station_lines(by_station.get(s["id"], []), alerts.get(s["id"]))
        shown_ids = {s["id"] for s, _ in shown}
        rest = sorted((s for s in stations if s["id"] not in shown_ids), key=natural_key)
        if rest:
            lines += ["", "Other stations" if shown else "Stations"]
            lines += [_station_one_line(s, by_station.get(s["id"], []), alerts.get(s["id"])) for s in rest]
    else:
        detail = _station_lines(by_station.get(stations[0]["id"], []), None, products_only=True)
        if detail:
            lines += ["", "Stock at the end of the day", *detail]

    lines += ["", "You get this e-mail because the daily summary is on in your notification settings."]
    return {
        "subject": f"FMS daily summary for {short_date(date)}: {litres(vol)}, {kwacha(amt)}",
        "text": "\n".join(lines),
        "short_text": f"{short_date(date)}: {litres(vol)} sold, {kwacha(amt)} at {where}"
        + (f". {n_alerts:,} alert{'s' if n_alerts != 1 else ''}" if n_alerts else ""),
    }


# Up to this many stations every station is shown in full.
FULL_DETAIL_UP_TO = 5
# With more, stations with critical alerts or a stock difference this large come first, in full.
STOCK_DIFF_ATTENTION_L = 50.0
ATTENTION_DETAIL_MAX = 10


def natural_key(s: dict[str, Any]) -> list[Any]:
    """Sort "Station 15" before "Station 115"."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", f"{s['name']} {s['code']}")]


def _attention(rows: list[dict[str, Any]], alerts: dict[str, int] | None) -> tuple[int, float] | None:
    """(critical alerts, largest stock difference) when the station needs a look, else None."""
    critical = (alerts or {}).get("critical", 0)
    diff = max((abs(num(r["variance_l"]) or 0) for r in rows), default=0.0)
    return (critical, diff) if critical or diff >= STOCK_DIFF_ATTENTION_L else None


def _station_one_line(s: dict[str, Any], rows: list[dict[str, Any]], alerts: dict[str, int] | None) -> str:
    vol = sum(num(r["sales_volume_l"]) or 0 for r in rows)
    amt = sum(num(r["sales_amount"]) or 0 for r in rows)
    line = f"  {s['name']} ({s['code']}): " + (f"{litres(vol)}, {kwacha(amt)}" if rows else "no sales")
    if alerts and alerts["total"]:
        line += f", {alerts['total']:,} alert{'s' if alerts['total'] != 1 else ''}"
    return line


def _station_lines(rows: list[dict[str, Any]], alerts: dict[str, int] | None, products_only: bool = False) -> list[str]:
    out: list[str] = []
    if not rows and not products_only:
        out.append("  No sales were recorded.")
    for r in sorted(rows, key=lambda r: r["product_code"]):
        parts = [] if products_only else [f"{litres(num(r['sales_volume_l']) or 0)}, {kwacha(num(r['sales_amount']) or 0)}"]
        if r["closing_stock_l"] is not None:
            parts.append(f"{litres(num(r['closing_stock_l']) or 0)} in stock")
        variance = num(r["variance_l"])
        if variance:
            parts.append(f"{litres(abs(variance))} {'short' if variance > 0 else 'over'}")
        if parts:
            out.append(f"  {r['product_code']}: " + ", ".join(parts))
    if alerts and not products_only:
        out.append(f"  Alerts: {alerts['total']:,}" + (f" ({alerts['critical']:,} critical)" if alerts["critical"] else ""))
    return out


def handle(ctx: HandlerContext) -> None:
    payload = ctx.job.payload if ctx.job and isinstance(ctx.job.payload, dict) else {}
    user_id = req.uuid(payload, "user_id")
    date = req.date(payload, "date")

    user = ctx.db.one(
        """SELECT u.id, u.email::text AS email, u.role, u.company_id,
                  coalesce((SELECT array_agg(d.token ORDER BY d.created_at) FROM fms.user_devices d WHERE d.user_id = u.id), '{}') AS tokens
             FROM fms.users u JOIN fms.notification_preferences np ON np.user_id = u.id
            WHERE u.id = $1::uuid AND u.is_active AND np.daily_summary AND u.role IN ('owner', 'manager')""",
        [user_id],
    )
    if not user:
        ctx.log.info("daily summary skipped: no longer wanted", user_id=user_id)
        return
    stations = ctx.db.query(
        """SELECT s.id::text AS id, s.code, s.name FROM fms.stations s
            WHERE s.status <> 'closed' AND (
                  ($2 = 'owner' AND s.company_id = $3::uuid)
               OR ($2 = 'manager' AND EXISTS (SELECT 1 FROM fms.user_station_access a WHERE a.user_id = $1::uuid AND a.station_id = s.id)))
            ORDER BY s.name""",
        [user_id, user["role"], user["company_id"]],
    )
    if not stations:
        ctx.log.info("daily summary skipped: no stations", user_id=user_id)
        return
    ids = [s["id"] for s in stations]

    pending = ctx.db.one(
        """SELECT count(*)::int AS n FROM fms.jobs
            WHERE kind = 'rollup' AND status IN ('queued', 'running') AND payload->>'business_date' = $1 AND payload->>'station_id' = ANY($2::text[])""",
        [date, ids],
    )
    if pending and pending["n"] > 0:
        raise JobError(f"waiting for {pending['n']} rollup job(s) for {date}", True, "ROLLUP_PENDING")

    rows = ctx.db.query(
        """SELECT station_id::text AS station_id, product_code, sales_volume_l, sales_amount, tx_count, closing_stock_l, variance_l
             FROM fms.daily_station_product WHERE business_date = $1::date AND station_id = ANY($2::uuid[])""",
        [date, ids],
    )
    tz = ctx.config.scheduler.time_zone
    alert_rows = ctx.db.query(
        """SELECT station_id::text AS station_id, count(*)::int AS total, count(*) FILTER (WHERE severity = 'critical')::int AS critical
             FROM fms.alerts
            WHERE station_id = ANY($2::uuid[])
              AND occurred_at >= ($1::date)::timestamp AT TIME ZONE $3 AND occurred_at < ($1::date + 1)::timestamp AT TIME ZONE $3
              AND fms.alert_cleared_code(code, data) IS NULL  -- "pump back online", "alarm cleared": not problems
            GROUP BY station_id""",
        [date, ids, tz],
    )
    alerts = {a["station_id"]: {"total": a["total"], "critical": a["critical"]} for a in alert_rows}

    s = summary_text(date, stations, rows, alerts)
    deliver(
        ctx,
        Notification(
            station={},
            alert={},
            severity="info",
            subject=s["subject"],
            text=s["text"],
            recipients={"emails": [user["email"]], "phones": [], "push": list(user["tokens"] or [])},
            kind="daily_summary",
            short_text=s["short_text"],
            data={"date": date},
        ),
    )


daily_summary_handler = JobHandler(kind="daily_summary", handle=handle)
