"""In-process mock ZRA VSDC for development and tests (packages/zra-client/src/mock.ts).

Endpoints (see spec.py): selectInitInfo, saveItem, saveStockItems, saveStockMaster, saveSales.
Behaviour:
  - deterministic receipt numbers (sequential per tpin+bhfId) and signatures (HMAC of the invoice);
  - idempotent on cisInvcNo: a repeat returns resultCd '994' (duplicate) WITH the original receipt data;
  - basic payload validation -> resultCd '910';
  - failure injection via GET/POST /__mock/fail?mode=timeout|5xx|reject|duplicate_nodata|vsdc_error&count=N
    (or MockVsdc.fail());
  - GET /__mock/state (counters, receipts), POST /__mock/reset, GET /healthz;
  - GET /qr?sdcId&rcptNo&sign: the HTML page a receipt's QR code opens (qrCodeUrl), confirming the
    receipt and its signature (200), or saying it is unknown / its signature differs (404).

    mock = start_mock_vsdc()          # ephemeral port on 127.0.0.1
    mock.url, mock.fail("5xx", 1), mock.state(), mock.reset(), mock.close()
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import html
import json
import math
import re
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Self
from urllib.parse import parse_qs, quote, urlsplit

from ..jscompat import js_dumps, js_number, js_round, js_str, js_sum, js_truthy
from .spec import VSDC_SPEC
from .vsdctime import format_vsdc_datetime

FAIL_MODES = ["timeout", "5xx", "reject", "duplicate_nodata", "vsdc_error"]
_D14 = re.compile(r"[0-9]{14}")
_D8 = re.compile(r"[0-9]{8}")


def _encode_uri_component(s: str) -> str:
    return quote(s, safe="-_.!~*'()")


class MockVsdc:
    def __init__(
        self,
        port: int = 0,
        host: str = "127.0.0.1",
        signing_key: str = "mock-vsdc-signing-key",
        fail_mode: str | None = None,
        fail_count: int = 0,
        now: Callable[[], dt.datetime] | None = None,
        log: Callable[..., None] | None = None,
    ) -> None:
        self._signing_key = signing_key
        self._initial_fail = (fail_mode, fail_count)
        self._now = now or (lambda: dt.datetime.now(dt.UTC))
        self._log = log or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._closing = threading.Event()
        self._counters: dict[str, int] = {}
        self._issued: dict[str, dict[str, Any]] = {}  # sdcId:rcptNo -> receipt (QR verification page)
        self._state: dict[str, Any] = {}
        self.reset()

        mock = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _any(self) -> None:
                mock._handle(self)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _any

        self._server = ThreadingHTTPServer((host, port), Handler)
        self._server.daemon_threads = True
        self.port = self._server.server_address[1]
        h = host if host not in ("0.0.0.0", "::", "") else "127.0.0.1"
        self.url = f"http://{h}:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, name="mock-vsdc", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ control

    def reset(self) -> None:
        with self._lock:
            mode, count = self._initial_fail
            self._state = {"requests": {}, "receipts": {}, "items": [], "fail": {"mode": mode, "remaining": count}}
            if self._state["fail"]["mode"] and self._state["fail"]["remaining"] <= 0:
                self._state["fail"]["remaining"] = math.inf
            self._counters.clear()
            self._issued.clear()

    def fail(self, mode: str | None, count: float = 1) -> None:
        """Programmatic failure injection (same as /__mock/fail). count <= 0 means forever."""
        with self._lock:
            self._state["fail"] = {"mode": mode, "remaining": count if count > 0 else math.inf} if mode else {"mode": None, "remaining": 0}

    def state(self) -> dict[str, Any]:
        return self._state

    def close(self) -> None:
        self._closing.set()  # releases held ('timeout') requests without answering
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ helpers

    def _sign(self, s: str, length: int = 16) -> str:
        return hmac.new(self._signing_key.encode(), s.encode(), hashlib.sha256).hexdigest()[:length].upper()

    @staticmethod
    def _group(s: str) -> str:
        return "-".join(s[i : i + 4] for i in range(0, len(s), 4))

    def _take_failure(self) -> str | None:
        with self._lock:
            f = self._state["fail"]
            if not f["mode"] or f["remaining"] <= 0:
                return None
            f["remaining"] -= 1
            m = f["mode"]
            if f["remaining"] <= 0:
                f["mode"] = None
            return m

    # ------------------------------------------------------------ http

    def _send(self, h: BaseHTTPRequestHandler, status: int, body: Any) -> None:
        text = js_dumps(body).encode("utf-8")
        h.send_response(status)
        h.send_header("content-type", "application/json")
        h.send_header("content-length", str(len(text)))
        h.end_headers()
        if h.command != "HEAD":
            h.wfile.write(text)

    def _qr_page(self, h: BaseHTTPRequestHandler, qs: dict[str, list[str]]) -> None:
        sdc_id = qs.get("sdcId", [""])[0]
        rcpt_no = qs.get("rcptNo", [""])[0]
        sign = qs.get("sign", [""])[0]
        with self._lock:
            found = self._issued.get(f"{sdc_id}:{rcpt_no}")
        status = "unknown" if not found else "valid" if found["receipt"]["rcptSign"] == sign else "mismatch"
        text = render_qr_page(sdc_id, rcpt_no, sign, status, found).encode("utf-8")
        h.send_response(200 if status == "valid" else 404)
        h.send_header("content-type", "text/html; charset=utf-8")
        h.send_header("content-length", str(len(text)))
        h.send_header("cache-control", "no-store")
        h.end_headers()
        if h.command != "HEAD":
            h.wfile.write(text)

    def _vsdc(self, h: BaseHTTPRequestHandler, result_cd: str, result_msg: str, data: Any = None) -> None:
        self._send(h, 200, {"resultCd": result_cd, "resultMsg": result_msg, "resultDt": format_vsdc_datetime(self._now()), "data": data})

    def _hold(self, h: BaseHTTPRequestHandler) -> None:
        # Never answer; the connection is dropped when the mock closes.
        self._closing.wait()
        h.close_connection = True

    def _handle(self, h: BaseHTTPRequestHandler) -> None:
        try:
            u = urlsplit(h.path)
            path = u.path
            qs = parse_qs(u.query, keep_blank_values=True)
            if path == "/healthz":
                return self._send(h, 200, {"ok": True})
            if path == "/__mock/state":
                with self._lock:
                    return self._send(h, 200, self._state)
            if path == "/__mock/reset":
                self.reset()
                return self._send(h, 200, {"ok": True})
            if path == "/qr" and h.command in ("GET", "HEAD"):
                return self._qr_page(h, qs)
            if path == "/__mock/fail":
                mode = qs["mode"][0] if "mode" in qs else None
                with self._lock:
                    if mode == "none" or mode is None:
                        self._state["fail"] = {"mode": None, "remaining": 0}
                    elif mode in FAIL_MODES:
                        count = js_number(qs["count"][0] if "count" in qs else "1")
                        self._state["fail"] = {"mode": mode, "remaining": count if count > 0 else math.inf}
                    else:
                        return self._send(h, 400, {"error": f"unknown mode {mode}", "modes": FAIL_MODES})
                    return self._send(h, 200, {"ok": True, "fail": self._state["fail"]})
            if h.command != "POST":
                return self._send(h, 405, {"error": "method not allowed"})

            length = int(h.headers.get("content-length") or 0)
            raw = h.rfile.read(length).decode("utf-8") if length else ""
            try:
                body = json.loads(raw) if raw else {}
            except ValueError:
                return self._vsdc(h, "911", "There is no request full text")
            if not isinstance(body, dict):
                body = {}
            with self._lock:
                self._state["requests"][path] = self._state["requests"].get(path, 0) + 1
            self._log("mock-vsdc request", {"path": path, "cisInvcNo": body.get("cisInvcNo")})

            p = VSDC_SPEC.paths
            if path not in p.all():
                return self._send(h, 404, {"error": "not found"})

            failure = self._take_failure()
            if failure == "5xx":
                return self._send(h, 503, {"error": "injected 5xx"})
            if failure == "reject":
                return self._vsdc(h, "910", "Request parameter error (injected)")
            if failure == "vsdc_error":
                return self._vsdc(h, "894", "Unable to connect to the server (injected)")
            if failure == "timeout" and path != p.saveSales:
                return self._hold(h)

            if path == p.selectInitInfo:
                if not js_truthy(body.get("tpin")) or not js_truthy(body.get("bhfId")) or not js_truthy(body.get("dvcSrlNo")):
                    return self._vsdc(h, "910", "Request parameter error")
                tpin, bhf = js_str(body["tpin"]), js_str(body["bhfId"])
                return self._vsdc(
                    h,
                    "000",
                    "It is succeeded",
                    {
                        "info": {
                            "tpin": body["tpin"],
                            "taxprNm": "MOCK TAXPAYER",
                            "bhfId": body["bhfId"],
                            "bhfNm": f"Branch {bhf}",
                            "sdcId": f"SDC0{bhf}{tpin[-4:]}",
                            "mrcNo": f"MRC{tpin[-4:]}{bhf}01",
                            "dvcSrlNo": body["dvcSrlNo"],
                            "lastSaleInvcNo": self._counters.get(f"{tpin}:{bhf}", 0),
                        }
                    },
                )
            if path == p.saveItem:
                if not js_truthy(body.get("itemCd")) or not js_truthy(body.get("itemNm")):
                    return self._vsdc(h, "910", "Request parameter error")
                with self._lock:
                    if js_str(body["itemCd"]) not in self._state["items"]:
                        self._state["items"].append(js_str(body["itemCd"]))
                return self._vsdc(h, "000", "It is succeeded")
            if path in (p.saveStockItems, p.saveStockMaster):
                return self._vsdc(h, "000", "It is succeeded")
            if path == p.saveSales:
                return self._handle_sale(h, body, failure)
            return self._send(h, 404, {"error": "not found"})
        except Exception as err:  # noqa: BLE001
            try:
                self._send(h, 500, {"error": str(err)})
            except Exception:  # noqa: BLE001, S110
                pass

    def _handle_sale(self, h: BaseHTTPRequestHandler, body: dict[str, Any], failure: str | None) -> None:
        errors: list[str] = []
        if not js_truthy(body.get("tpin")):
            errors.append("tpin")
        if not js_truthy(body.get("bhfId")):
            errors.append("bhfId")
        if not js_truthy(body.get("cisInvcNo")):
            errors.append("cisInvcNo")
        cfm = body.get("cfmDt")
        if not _D14.fullmatch("" if cfm is None else js_str(cfm)):
            errors.append("cfmDt")
        sdt = body.get("salesDt")
        if not _D8.fullmatch("" if sdt is None else js_str(sdt)):
            errors.append("salesDt")
        items = body.get("itemList")
        if not isinstance(items, list) or len(items) == 0:
            errors.append("itemList")
        else:
            if body.get("totItemCnt") != len(items) or isinstance(body.get("totItemCnt"), bool):
                errors.append("totItemCnt")
            total = js_sum(js_number(i.get("totAmt") if isinstance(i, dict) else None) for i in items)
            s = js_round(total * 100) / 100
            if abs(s - js_number(body.get("totAmt"))) > 0.01:
                errors.append("totAmt")
        if errors:
            return self._vsdc(h, "910", f"Request parameter error: {', '.join(errors)}")

        tpin, bhf = js_str(body["tpin"]), js_str(body["bhfId"])
        key = f"{tpin}:{bhf}:{js_str(body['cisInvcNo'])}"
        with self._lock:
            existing = self._state["receipts"].get(key)
            if existing is None:
                ck = f"{tpin}:{bhf}"
                rcpt_no = self._counters.get(ck, 0) + 1
                self._counters[ck] = rcpt_no
                sdc_id = f"SDC0{bhf}{tpin[-4:]}"
                rcpt_sign = self._group(self._sign(f"sign:{key}:{rcpt_no}"))
                receipt = {
                    "rcptNo": rcpt_no,
                    "intrlData": self._group(self._sign(f"intrl:{key}:{rcpt_no}", 26)),
                    "rcptSign": rcpt_sign,
                    "totRcptNo": rcpt_no,
                    "vsdcRcptPbctDate": format_vsdc_datetime(self._now()),
                    "sdcId": sdc_id,
                    "mrcNo": f"MRC{tpin[-4:]}{bhf}01",
                    "qrCodeUrl": f"{self.url}/qr?sdcId={_encode_uri_component(sdc_id)}&rcptNo={rcpt_no}&sign={_encode_uri_component(rcpt_sign)}",
                }
                self._state["receipts"][key] = receipt
                self._issued[f"{sdc_id}:{rcpt_no}"] = {
                    "receipt": receipt,
                    "cisInvcNo": js_str(body["cisInvcNo"]),
                    "totAmt": js_number(body.get("totAmt")),
                    "salesDt": js_str(body.get("salesDt") or ""),
                    "items": [
                        {"name": js_str(i.get("itemNm")), "qty": js_number(i.get("qty")), "amount": js_number(i.get("totAmt"))}
                        for i in items
                        if isinstance(i, dict)
                    ],
                }
        if existing is not None:
            if failure == "duplicate_nodata":
                return self._vsdc(h, "994", "Overlapped data")
            return self._vsdc(h, "994", "Overlapped data", existing)
        # 'timeout' after commit simulates the worst case: ZRA signed it but the client never saw the answer.
        if failure == "timeout":
            return self._hold(h)
        return self._vsdc(h, "000", "It is succeeded", receipt)


_QR_HEAD = {
    "valid": ("#166534", "#DCFCE7", "Valid fiscal receipt", "This receipt was signed by the VSDC and the signature matches."),
    "mismatch": (
        "#991B1B",
        "#FEE2E2",
        "Signature does not match",
        "A receipt with this number exists, but the signature on it is different. The receipt may have been altered.",
    ),
    "unknown": (
        "#92400E",
        "#FEF3C7",
        "Receipt not found",
        (
            "This mock VSDC has no record of the receipt. It keeps receipts in memory only, so receipts signed before it "
            "last restarted (and seeded demo data) cannot be checked."
        ),
    ),
}


def _money(n: float) -> str:
    return f"K {n:,.2f}"


def render_qr_page(sdc_id: str, rcpt_no: str, sign: str, status: str, found: dict[str, Any] | None) -> str:
    """The page a receipt's QR code opens: the mock's stand-in for ZRA's public invoice verification (mock.ts)."""
    e = html.escape
    fg, bg, title, msg = _QR_HEAD[status]

    def row(k: str, v: str) -> str:
        return f"<tr><th>{e(k)}</th><td>{v}</td></tr>"

    rows = [
        row("SDC ID", f"<code>{e(sdc_id or '—')}</code>"),
        row("Receipt no", f"<code>{e(rcpt_no or '—')}</code>"),
        row("Signature", f"<code>{e(sign or '—')}</code>"),
    ]
    if found and status == "valid":
        d = found["salesDt"]
        sd = f"{d[6:8]}/{d[4:6]}/{d[0:4]}" if _D8.fullmatch(d) else d
        signed = found["receipt"]["vsdcRcptPbctDate"]
        if _D14.fullmatch(signed):
            signed = f"{signed[6:8]}/{signed[4:6]}/{signed[0:4]} {signed[8:10]}:{signed[10:12]}:{signed[12:14]}"
        rows += [
            row("Invoice no", f"<code>{e(found['cisInvcNo'])}</code>"),
            row("Sale date", e(sd)),
            row("Signed at", e(signed)),
            row("MRC no", f"<code>{e(found['receipt']['mrcNo'])}</code>"),
            *(row(i["name"], f"{e(js_str(i['qty']))} L · {e(_money(i['amount']))}") for i in found["items"]),
            row("Total", f"<strong>{e(_money(found['totAmt']))}</strong>"),
        ]
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Verify fiscal receipt · Mock ZRA VSDC</title>"
        "<style>body{font-family:system-ui,sans-serif;background:#F3F4F6;color:#111827;margin:0;padding:16px}"
        "main{max-width:520px;margin:24px auto;background:#fff;border-radius:12px;border:1px solid #E5E7EB;overflow:hidden}"
        f".st{{padding:16px 20px;background:{bg};color:{fg}}}.st h1{{margin:0 0 4px;font-size:20px}}.st p{{margin:0}}"
        "table{width:100%;border-collapse:collapse}th,td{padding:10px 20px;border-top:1px solid #E5E7EB;text-align:left;vertical-align:top}"
        "th{width:38%;color:#6B7280;font-weight:600}code{font-size:13px;word-break:break-all}"
        "footer{padding:12px 20px;color:#6B7280;font-size:13px;border-top:1px solid #E5E7EB}</style>"
        f'</head><body><main><div class="st" data-status="{status}"><h1>{e(title)}</h1><p>{e(msg)}</p></div>'
        f"<table>{''.join(rows)}</table><footer>Mock ZRA Smart Invoice VSDC (development). "
        "In production this link opens ZRA's own verification portal.</footer></main></body></html>"
    )


def start_mock_vsdc(port: int = 0, host: str = "127.0.0.1", **kw: Any) -> MockVsdc:
    """startMockVsdc: start the mock on host:port (0 = ephemeral) and return its handle."""
    return MockVsdc(port=port, host=host, **kw)
