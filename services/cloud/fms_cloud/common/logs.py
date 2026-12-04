"""One-line JSON logs, shaped like the pino logs of the node services.

Debug and info lines go to stdout, warnings and errors to stderr. Log collectors that read no level
from the line (Railway, plain `docker logs` setups) take stderr as errors, so routine lines must not
go there.
"""

from __future__ import annotations

import json
import logging
import sys
import time

_LEVELS = {"DEBUG": 20, "INFO": 30, "WARNING": 40, "ERROR": 50, "CRITICAL": 60}
_SKIP = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str = "fms", **kw) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        out = {
            "level": _LEVELS.get(record.levelname, 30),
            "time": int(time.time() * 1000),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _SKIP and not k.startswith("_"):
                out[k] = v
        if record.exc_info:
            out["err"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


class StdStreamsHandler(logging.StreamHandler):
    """Info and below to stdout, warnings and above to stderr (see the module docstring)."""

    def __init__(self) -> None:
        super().__init__(sys.stdout)

    def emit(self, record: logging.LogRecord) -> None:
        # Looked up per record so redirected streams (tests, gunicorn) are honoured. Handler.handle
        # holds the handler's lock around emit, so switching the stream here is thread-safe.
        self.stream = sys.stderr if record.levelno >= logging.WARNING else sys.stdout
        super().emit(record)
