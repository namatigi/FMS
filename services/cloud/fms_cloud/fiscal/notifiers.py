"""Pluggable alert notifiers for the `notify` job (services/fiscal-worker/src/notifiers.ts).

Every notifier receives the same Notification and returns how many recipients it sent to. Channels
are enabled by environment variables:
  (always)          LogNotifier       - writes the alert to the worker log (the dev / test sender)
  SMTP_HOST         SmtpNotifier      - e-mail over SMTP (STARTTLS on 587, TLS on 465; SMTP_USERNAME /
                                        SMTP_PASSWORD if the server needs a login)
  SMS_GATEWAY_URL   SmsNotifier       - POSTs {to, message} JSON to an SMS gateway (Bearer SMS_GATEWAY_TOKEN)
  EXPO_PUSH=true    ExpoPushNotifier  - push to the mobile app through Expo's push service (Expo push
                                        tokens; EXPO_ACCESS_TOKEN if the project requires one)
  FCM_PROJECT_ID    FcmNotifier       - stub: logs the push to raw FCM tokens; needs FCM HTTP v1 credentials
"""

from __future__ import annotations

import smtplib
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Any, Protocol

import httpx

from .config import WorkerConfig
from .core import JobError, Log
from .jscompat import js_dumps


@dataclass
class Notification:
    station: dict[str, Any]  # {id, code, name, province_id, company_id}; {} when not about one station
    alert: dict[str, Any]
    severity: str
    subject: str
    text: str
    recipients: dict[str, list[str]]  # {emails, phones, push}
    kind: str = "alert"  # alert | daily_summary
    # Push body when it should differ from `text` (a one-line summary of a long e-mail).
    short_text: str | None = None
    # Extra fields for the push payload `data` (the app routes on data.type).
    data: dict[str, Any] | None = None


class Notifier(Protocol):
    channel: str

    def send(self, n: Notification) -> int | None: ...


class LogNotifier:
    channel = "log"

    def __init__(self, log: Log) -> None:
        self.log = log

    def send(self, n: Notification) -> int:
        r = n.recipients
        # Push tokens are credentials for a phone: count them, never log them.
        self.log.warning(
            n.subject,
            kind=n.kind,
            station=n.station.get("code"),
            severity=n.severity,
            alert=n.alert,
            recipients={"emails": r.get("emails", []), "phones": r.get("phones", []), "push": len(r.get("push", []))},
        )
        return 0


def _is_expo_token(t: str) -> bool:
    return t.startswith(("ExponentPushToken[", "ExpoPushToken["))


class SmtpNotifier:
    """One e-mail per alert. Recipients are envelope-only (Bcc), so they do not see each other."""

    channel = "email"

    def __init__(self, cfg: dict[str, Any], log: Log, smtp_factory: Callable[..., smtplib.SMTP] | None = None) -> None:
        self.cfg = cfg
        self.log = log
        port = int(cfg["port"])
        self.security = cfg.get("security") or ("ssl" if port == 465 else "starttls" if port == 587 else "none")
        self.smtp_factory = smtp_factory or (smtplib.SMTP_SSL if self.security == "ssl" else smtplib.SMTP)

    def message(self, n: Notification) -> EmailMessage:
        m = EmailMessage()
        m["From"] = self.cfg["from"]
        m["To"] = self.cfg["from"]
        m["Subject"] = n.subject
        m["Date"] = formatdate(localtime=False)
        m["Message-ID"] = make_msgid(domain=self.cfg["from"].rsplit("@", 1)[-1].strip("> ") or None)
        footer = f"\n\nStation: {n.station['name']} ({n.station['code']})\nSeverity: {n.severity}" if n.station.get("code") else ""
        m.set_content(f"{n.text}{footer}\n")
        return m

    def send(self, n: Notification) -> int:
        to = n.recipients.get("emails", [])
        if not to:
            return 0
        timeout = float(self.cfg.get("timeout_s", 15))
        try:
            if self.security == "ssl":
                s = self.smtp_factory(self.cfg["host"], int(self.cfg["port"]), timeout=timeout, context=ssl.create_default_context())
            else:
                s = self.smtp_factory(self.cfg["host"], int(self.cfg["port"]), timeout=timeout)
            with s:
                if self.security == "starttls":
                    s.starttls(context=ssl.create_default_context())
                if self.cfg.get("username"):
                    s.login(self.cfg["username"], self.cfg.get("password") or "")
                refused = s.send_message(self.message(n), to_addrs=to)
        except smtplib.SMTPRecipientsRefused as err:
            raise JobError(f"SMTP refused every recipient ({len(err.recipients)})", False) from err
        except (smtplib.SMTPException, OSError) as err:
            raise JobError(f"SMTP {type(err).__name__}: {err}", True) from err
        if refused:
            # Some addresses were refused: the rest got it. Retrying would resend to them.
            self.log.warning("email notification: some recipients refused", refused=len(refused))
        self.log.info("email notification sent", to=len(to) - len(refused))
        return len(to) - len(refused)


class SmsNotifier:
    channel = "sms"

    def __init__(self, cfg: dict[str, Any], log: Log, http: httpx.Client | None = None) -> None:
        self.cfg = cfg
        self.log = log
        self.http = http or httpx.Client()

    def send(self, n: Notification) -> int:
        phones = n.recipients.get("phones", [])
        if not phones:
            return 0
        headers = {"content-type": "application/json"}
        if self.cfg.get("token"):
            headers["authorization"] = f"Bearer {self.cfg['token']}"
        body = js_dumps({"to": phones, "message": f"{n.subject}\n{n.text}"[:480]})
        res = self.http.post(self.cfg["url"], headers=headers, content=body.encode("utf-8"), timeout=10.0)
        if not (200 <= res.status_code <= 299):
            raise JobError(f"SMS gateway HTTP {res.status_code}", True)
        self.log.info("sms notification sent", to=len(phones))
        return len(phones)


class ExpoPushNotifier:
    """Push through Expo's push service (https://docs.expo.dev/push-notifications/sending-notifications/).

    Tokens Expo reports as DeviceNotRegistered (app removed, sign-in moved) are passed to
    `forget_tokens` so they are not sent to again.
    """

    channel = "push"
    BATCH = 100  # Expo's limit per request

    def __init__(
        self, cfg: dict[str, Any], log: Log, http: httpx.Client | None = None, forget_tokens: Callable[[list[str]], None] | None = None
    ) -> None:
        self.cfg = cfg
        self.log = log
        self.http = http or httpx.Client()
        self.forget_tokens = forget_tokens

    def messages(self, n: Notification, tokens: list[str]) -> list[dict[str, Any]]:
        a = n.alert if isinstance(n.alert, dict) else {}
        if n.kind == "alert":
            data = {
                "type": "alert",
                "alert_id": a.get("id") or a.get("alert_id"),
                "station_id": n.station.get("id"),
                "severity": n.severity,
            }
        else:
            data = {"type": n.kind, **(n.data or {})}
        return [
            {
                "to": t,
                "title": n.subject,
                "body": (n.short_text or n.text)[:240],
                "data": data,
                "sound": "default",
                "channelId": "alerts",  # the Android channel the app creates
                "priority": "high" if n.severity == "critical" else "default",
            }
            for t in tokens
        ]

    def send(self, n: Notification) -> int:
        tokens = [t for t in n.recipients.get("push", []) if _is_expo_token(t)]
        if not tokens:
            return 0
        headers = {"content-type": "application/json", "accept": "application/json"}
        if self.cfg.get("access_token"):
            headers["authorization"] = f"Bearer {self.cfg['access_token']}"
        sent, gone, errors = 0, [], []
        for i in range(0, len(tokens), self.BATCH):
            batch = tokens[i : i + self.BATCH]
            res = self.http.post(self.cfg["url"], headers=headers, content=js_dumps(self.messages(n, batch)).encode("utf-8"), timeout=10.0)
            if not (200 <= res.status_code <= 299):
                raise JobError(f"Expo push HTTP {res.status_code}", res.status_code >= 500 or res.status_code == 429)
            tickets = (res.json() or {}).get("data") or []
            for token, ticket in zip(batch, tickets, strict=False):
                if ticket.get("status") == "ok":
                    sent += 1
                elif (ticket.get("details") or {}).get("error") == "DeviceNotRegistered":
                    gone.append(token)
                else:
                    errors.append(ticket.get("message") or "error")
        if gone and self.forget_tokens:
            self.forget_tokens(gone)
        self.log.info("push notification sent", to=sent, unregistered=len(gone), errors=len(errors))
        if errors and not sent:
            # Nothing was delivered: retry later. Partial failures are not retried (it would resend).
            raise JobError(f"Expo push failed: {errors[0]}", True)
        return sent


class FcmNotifier:
    channel = "push_fcm"

    def __init__(self, cfg: dict[str, Any], log: Log) -> None:
        self.cfg = cfg
        self.log = log

    def send(self, n: Notification) -> int:
        tokens = [t for t in n.recipients.get("push", []) if not _is_expo_token(t)]
        # Stub: needs FCM HTTP v1 OAuth credentials.
        self.log.info("push notification (FCM stub)", project=self.cfg["projectId"], tokens=len(tokens), title=n.subject)
        return 0


def notifiers_from_config(
    cfg: WorkerConfig, log: Log, http: httpx.Client | None = None, forget_tokens: Callable[[list[str]], None] | None = None
) -> list[Notifier]:
    out: list[Notifier] = [LogNotifier(log)]
    if cfg.notify.smtp:
        out.append(SmtpNotifier(cfg.notify.smtp, log))
    if cfg.notify.sms:
        out.append(SmsNotifier(cfg.notify.sms, log, http))
    if cfg.notify.expo:
        out.append(ExpoPushNotifier(cfg.notify.expo, log, http, forget_tokens))
    if cfg.notify.fcm:
        out.append(FcmNotifier(cfg.notify.fcm, log))
    return out
