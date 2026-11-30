"""`notify`: alert notifications. payload: {station_id, alert, alert_id?}

Recipients: the company's contact email / phone, plus the company's owners and the managers of the
station who want this kind of alert (fms.notification_preferences; no row = the defaults), with
their registered phones for push (fms.user_devices).

Each channel that succeeds is recorded in fms.notification_deliveries, so when one channel fails and
the job is retried, only the channels that have not sent yet send again.
"""

from __future__ import annotations

from typing import Any

from ..core import JobError, error_message, permanent, req
from ..jscompat import js_str, js_truthy
from ..notifiers import Notification
from .base import HandlerContext, JobHandler


def preference_for(alert: dict[str, Any]) -> str:
    """The notification_preferences column that decides whether a user is told about this alert."""
    if alert.get("code") == "LowStock":
        return "low_stock"
    return "critical_alerts" if alert.get("severity") == "critical" else "warning_alerts"


def handle(ctx: HandlerContext) -> None:
    job = ctx.job
    payload = job.payload if job and isinstance(job.payload, dict) else {}
    station_id = req.uuid(payload, "station_id")
    alert = payload.get("alert")
    if alert is None:
        alert = {}
    a = alert if isinstance(alert, dict) else {}
    # Ingest and shift alerts carry the id beside the alert (payload.alert_id): put it on the alert,
    # so push data can open it (GET /alerts/:id).
    if a.get("id") is None and payload.get("alert_id") is not None:
        a = alert = {**a, "id": payload["alert_id"]}
    st = ctx.db.one(
        """SELECT s.id, s.code, s.name, s.province_id, s.company_id, c.contact_email, c.contact_phone
         FROM fms.stations s JOIN fms.companies c ON c.id = s.company_id WHERE s.id = $1::uuid""",
        [station_id],
    )
    if not st:
        raise permanent(f"station {station_id} not found", "STATION_NOT_FOUND")

    # Owners of the company + managers with access to the station, who want this kind of alert.
    pref = preference_for(a)  # a fixed column name, never user input
    users = ctx.db.query(
        f"""SELECT u.email::text AS email, u.phone,
                   coalesce((SELECT array_agg(d.token ORDER BY d.created_at) FROM fms.user_devices d WHERE d.user_id = u.id), '{{}}') AS tokens
              FROM fms.users u
              LEFT JOIN fms.notification_preferences np ON np.user_id = u.id
             WHERE u.is_active AND coalesce(np.{pref}, true) AND (
                   (u.role = 'owner' AND u.company_id = $2::uuid)
                OR (u.role = 'manager' AND EXISTS (SELECT 1 FROM fms.user_station_access a WHERE a.user_id = u.id AND a.station_id = $1::uuid)))""",
        [st["id"], st["company_id"]],
    )
    emails: dict[str, None] = {}
    phones: dict[str, None] = {}
    tokens: dict[str, None] = {}
    if st["contact_email"]:
        emails[st["contact_email"]] = None
    if st["contact_phone"]:
        phones[st["contact_phone"]] = None
    for u in users:
        emails[u["email"]] = None
        if u["phone"]:
            phones[u["phone"]] = None
        for t in u["tokens"] or []:
            tokens[t] = None

    severity = js_str(a.get("severity") if a.get("severity") is not None else "warning")
    code = js_str(a.get("code") if a.get("code") is not None else "Alert")
    parts = [a.get("message"), f"Time: {js_str(a.get('occurred_at'))}" if js_truthy(a.get("occurred_at")) else None]
    text = "\n".join(js_str(x) for x in parts if js_truthy(x)) or code
    n = Notification(
        station={"id": st["id"], "code": st["code"], "name": st["name"], "province_id": st["province_id"], "company_id": st["company_id"]},
        alert=alert,
        severity=severity,
        subject=f"[FMS {severity.upper()}] {code} at {st['name']} ({st['code']})",
        text=text,
        recipients={"emails": list(emails), "phones": list(phones), "push": list(tokens)},
    )

    deliver(ctx, n)


def deliver(ctx: HandlerContext, n: Notification) -> None:
    """Send through every enabled channel that has not already sent for this job.

    Each channel that succeeds is recorded in fms.notification_deliveries, so a retry after one
    channel failed only sends again on the channels that failed.
    """
    job = ctx.job
    done = (
        {r["channel"] for r in ctx.db.query("SELECT channel FROM fms.notification_deliveries WHERE job_id = $1", [job.id])}
        if job
        else set()
    )
    failures: list[str] = []
    for notifier in ctx.notifiers:
        if notifier.channel in done:
            continue
        try:
            sent = notifier.send(n)
            ctx.metrics.notifications.labels(channel=notifier.channel, outcome="sent").inc()
        except Exception as err:  # noqa: BLE001
            ctx.metrics.notifications.labels(channel=notifier.channel, outcome="error").inc()
            failures.append(f"{notifier.channel}: {error_message(err)}")
            continue
        if job:
            ctx.db.execute(
                "INSERT INTO fms.notification_deliveries (job_id, channel, recipients) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING",
                [job.id, notifier.channel, sent or 0],
            )
    if failures:
        raise JobError(f"notification channel(s) failed: {'; '.join(failures)}", True, "NOTIFY_FAILED")


notify_handler = JobHandler(kind="notify", handle=handle)
