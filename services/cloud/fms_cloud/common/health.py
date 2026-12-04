"""/healthz (liveness), /readyz (database reachable and migrated far enough, see schema.py) and /metrics."""

from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.urls import path

from .db import ping
from .jsonutil import json_response
from .metrics import metrics_view
from .schema import REQUIRED_MIGRATION, schema_ready


def healthz(request: HttpRequest) -> HttpResponse:
    return json_response({"status": "ok"})


def readyz(request: HttpRequest) -> HttpResponse:
    try:
        ping("default")
        if settings.RO_ALIAS != "default":
            ping(settings.RO_ALIAS)
        if not schema_ready():
            # New code, old schema: keep the previous version serving until migrate has run.
            msg = f"waiting for database migration {REQUIRED_MIGRATION}"
            return json_response({"error": {"code": "schema_behind", "message": msg}}, status=503)
        return json_response({"status": "ready"})
    except Exception as e:  # noqa: BLE001
        return json_response({"error": {"code": "not_ready", "message": str(e)}}, status=503)


urlpatterns = [
    path("healthz", healthz),
    path("readyz", readyz),
    path("metrics", metrics_view),
]
