"""`notify` job: who is told (preferences, push devices), no resend on retry, and the senders."""

from __future__ import annotations

import dataclasses
import json
import smtplib
from typing import Any, ClassVar, Self

import httpx
import pytest

from fms_cloud.fiscal.core import JobError, Log
from fms_cloud.fiscal.handlers.notify import handle, preference_for
from fms_cloud.fiscal.notifiers import ExpoPushNotifier, Notification, SmtpNotifier

from .conftest import LUS

MANAGER = "manager@zambezi.local"
OWNER = "owner@zambezi.local"
TOKEN = "ExponentPushToken[notify-test-manager]"


class Recorder:
    def __init__(self, channel: str, fail: int = 0) -> None:
        self.channel = channel
        self.fail = fail
        self.sent: list[Notification] = []

    def send(self, n: Notification) -> int:
        if self.fail > 0:
            self.fail -= 1
            raise RuntimeError(f"{self.channel} down")
        self.sent.append(n)
        return 1


@pytest.fixture
def people(q):
    """The manager has a phone registered; preferences start at the defaults."""
    q("DELETE FROM fms.notification_preferences WHERE user_id IN (SELECT id FROM fms.users WHERE email IN ($1, $2))", [MANAGER, OWNER])
    q(
        "INSERT INTO fms.user_devices (token, user_id, platform) SELECT $1, id, 'android' FROM fms.users WHERE email = $2 ON CONFLICT DO NOTHING",
        [TOKEN, MANAGER],
    )
    yield
    q("DELETE FROM fms.user_devices WHERE token = $1", [TOKEN])
    q("DELETE FROM fms.notification_preferences WHERE user_id IN (SELECT id FROM fms.users WHERE email IN ($1, $2))", [MANAGER, OWNER])


def _run(app, notifiers: list[Any], alert: dict[str, Any], job=None):
    if job is None:
        app.deps.queue.enqueue(kind="notify", payload={"station_id": LUS, "alert": alert})
        job = app.deps.queue.claim(["notify"], 1, "test-worker-1")[0]
    ctx = dataclasses.replace(app.worker._ctx(job), notifiers=notifiers)
    handle(ctx)
    return job


def test_preference_for_each_kind_of_alert():
    assert preference_for({"code": "GatewayOffline", "severity": "critical"}) == "critical_alerts"
    assert preference_for({"code": "TotalizerMismatch", "severity": "warning"}) == "warning_alerts"
    assert preference_for({"code": "LowStock", "severity": "critical"}) == "low_stock"


def test_tells_owners_and_station_managers_with_their_phones(app, people):
    rec = Recorder("push")
    _run(app, [rec], {"code": "GatewayOffline", "severity": "critical", "message": "No contact for 20 min"})
    r = rec.sent[0].recipients
    assert MANAGER in r["emails"] and OWNER in r["emails"]
    assert r["push"] == [TOKEN]
    assert rec.sent[0].subject.startswith("[FMS CRITICAL] GatewayOffline at ")


def test_the_alert_id_beside_the_alert_reaches_the_push_data(app, people):
    rec = Recorder("push")
    app.deps.queue.enqueue(
        kind="notify", payload={"station_id": LUS, "alert_id": 77, "alert": {"code": "TankLeak", "severity": "critical"}}
    )
    job = app.deps.queue.claim(["notify"], 1, "test-worker-1")[0]
    _run(app, [rec], {}, job=job)
    assert rec.sent[0].alert["id"] == 77


def test_respects_each_users_preferences(app, people, q):
    q(
        """INSERT INTO fms.notification_preferences (user_id, warning_alerts, low_stock)
           SELECT id, false, false FROM fms.users WHERE email = $1""",
        [MANAGER],
    )
    rec = Recorder("email")
    _run(app, [rec], {"code": "TotalizerMismatch", "severity": "warning"})
    _run(app, [rec], {"code": "LowStock", "severity": "warning"})
    _run(app, [rec], {"code": "GatewayOffline", "severity": "critical"})
    told = [(n.alert["code"], MANAGER in n.recipients["emails"], bool(n.recipients["push"])) for n in rec.sent]
    assert told == [("TotalizerMismatch", False, False), ("LowStock", False, False), ("GatewayOffline", True, True)]
    assert all(OWNER in n.recipients["emails"] for n in rec.sent), "the owner kept the defaults"


def test_a_retry_only_resends_the_channels_that_failed(app, people, q):
    email, sms = Recorder("email"), Recorder("sms", fail=1)
    alert = {"code": "GatewayOffline", "severity": "critical"}
    app.deps.queue.enqueue(kind="notify", payload={"station_id": LUS, "alert": alert})
    job = app.deps.queue.claim(["notify"], 1, "test-worker-1")[0]
    with pytest.raises(JobError, match="sms: sms down"):
        _run(app, [email, sms], alert, job=job)
    _run(app, [email, sms], alert, job=job)  # the retry
    assert len(email.sent) == 1, "email was not sent twice"
    assert len(sms.sent) == 1
    sent = {r["channel"] for r in q("SELECT channel FROM fms.notification_deliveries WHERE job_id = $1", [job.id])}
    assert sent == {"email", "sms"}


# ---------------------------------------------------------------- senders

N = Notification(
    station={"id": LUS, "code": "LUS-0001", "name": "Cairo Road", "province_id": 5, "company_id": "c"},
    alert={"id": 42, "code": "GatewayOffline", "severity": "critical"},
    severity="critical",
    subject="[FMS CRITICAL] GatewayOffline at Cairo Road (LUS-0001)",
    text="No contact for 20 min",
    recipients={
        "emails": ["a@x.zm", "b@x.zm"],
        "phones": [],
        "push": ["ExponentPushToken[a]", "ExponentPushToken[b]", "raw-fcm-token-123"],
    },
)


class FakeSmtp:
    instances: ClassVar[list[FakeSmtp]] = []

    def __init__(self, host: str, port: int, timeout: float, **kw: Any) -> None:
        self.host, self.port, self.kw = host, port, kw
        self.calls: list[str] = []
        self.sent: list[tuple[Any, list[str]]] = []
        self.refuse: dict[str, Any] = {}
        FakeSmtp.instances.append(self)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *a: object) -> None:
        self.calls.append("quit")

    def starttls(self, context: Any) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login:{user}")

    def send_message(self, msg: Any, to_addrs: list[str]) -> dict[str, Any]:
        self.sent.append((msg, to_addrs))
        return self.refuse


def test_smtp_sends_one_mail_with_hidden_recipients_over_starttls():
    FakeSmtp.instances.clear()
    cfg = {"host": "smtp.x.zm", "port": 587, "from": "FMS <alerts@x.zm>", "username": "alerts", "password": "pw"}
    assert SmtpNotifier(cfg, Log("t"), smtp_factory=FakeSmtp).send(N) == 2
    s = FakeSmtp.instances[0]
    assert s.calls == ["starttls", "login:alerts", "quit"]
    msg, to = s.sent[0]
    assert to == ["a@x.zm", "b@x.zm"]
    assert msg["To"] == "FMS <alerts@x.zm>" and "a@x.zm" not in str(msg)
    assert msg["Subject"] == N.subject
    assert "No contact for 20 min" in msg.get_content()


def test_smtp_connection_errors_are_retried_and_no_recipients_is_a_no_op():
    class Down(FakeSmtp):
        def __init__(self, *a: Any, **kw: Any) -> None:
            raise ConnectionRefusedError("refused")

    cfg = {"host": "smtp.x.zm", "port": 25, "from": "alerts@x.zm"}
    with pytest.raises(JobError) as e:
        SmtpNotifier(cfg, Log("t"), smtp_factory=Down).send(N)
    assert e.value.retryable
    assert SmtpNotifier(cfg, Log("t"), smtp_factory=Down).send(dataclasses.replace(N, recipients={"emails": []})) == 0
    assert SmtpNotifier(cfg, Log("t")).security == "none"
    assert SmtpNotifier({**cfg, "port": 465}, Log("t")).smtp_factory is smtplib.SMTP_SSL


def _expo(handler) -> tuple[ExpoPushNotifier, list[Any], list[list[str]]]:
    seen: list[Any] = []
    forgotten: list[list[str]] = []

    def respond(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append({"headers": req.headers, "body": body})
        return handler(body)

    http = httpx.Client(transport=httpx.MockTransport(respond))
    cfg = {"url": "https://push.test/send", "access_token": "expo-secret"}
    return ExpoPushNotifier(cfg, Log("t"), http, forget_tokens=forgotten.append), seen, forgotten


def test_expo_push_sends_expo_tokens_and_forgets_unregistered_phones():
    n, seen, forgotten = _expo(
        lambda body: httpx.Response(
            200,
            json={
                "data": [{"status": "ok", "id": "1"}, {"status": "error", "message": "gone", "details": {"error": "DeviceNotRegistered"}}]
            },
        )
    )
    assert n.send(N) == 1
    req = seen[0]
    assert req["headers"]["authorization"] == "Bearer expo-secret"
    assert [m["to"] for m in req["body"]] == ["ExponentPushToken[a]", "ExponentPushToken[b]"], "raw FCM tokens are not sent to Expo"
    m = req["body"][0]
    assert m["data"] == {"type": "alert", "alert_id": 42, "station_id": LUS, "severity": "critical"}
    assert m["channelId"] == "alerts" and m["priority"] == "high"
    assert forgotten == [["ExponentPushToken[b]"]]


def test_expo_push_retries_when_nothing_was_delivered():
    n, _, _ = _expo(lambda body: httpx.Response(503))
    with pytest.raises(JobError) as e:
        n.send(N)
    assert e.value.retryable
    n, _, _ = _expo(lambda body: httpx.Response(200, json={"data": [{"status": "error", "message": "MessageRateExceeded"}] * len(body)}))
    with pytest.raises(JobError, match="MessageRateExceeded"):
        n.send(N)
    n, seen, _ = _expo(lambda body: httpx.Response(500))
    assert n.send(dataclasses.replace(N, recipients={"push": ["raw-fcm-token-123"]})) == 0
    assert seen == []
