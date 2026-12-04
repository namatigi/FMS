"""Routine log lines go to stdout; only warnings and errors go to stderr (Railway reads stderr as errors)."""

from __future__ import annotations

import json
import logging

import pytest

from fms_cloud.common.logs import StdStreamsHandler


@pytest.fixture(autouse=True)
def root_at_info():
    """Tests run with LOG_LEVEL=silent; let info through to the handler settings.LOGGING installed."""
    root = logging.getLogger()
    assert any(isinstance(h, StdStreamsHandler) for h in root.handlers)
    before = root.level
    root.setLevel(logging.INFO)
    yield
    root.setLevel(before)


def lines(text: str) -> list[dict]:
    return [json.loads(x) for x in text.splitlines() if x.startswith("{")]


def test_info_goes_to_stdout_and_warnings_to_stderr(capsys):
    log = logging.getLogger("fms.fiscal_worker")  # configured by settings.LOGGING, like the services
    log.info("worker started", extra={"kinds": ["fiscalise"]})
    log.warning("vsdc slow")
    log.error("vsdc down")

    out, err = capsys.readouterr()
    assert [(x["msg"], x["level"]) for x in lines(out)] == [("worker started", 30)]
    assert lines(out)[0]["kinds"] == ["fiscalise"] and lines(out)[0]["logger"] == "fms.fiscal_worker"
    assert [(x["msg"], x["level"]) for x in lines(err)] == [("vsdc slow", 40), ("vsdc down", 50)]


def test_a_logged_exception_goes_to_stderr_with_its_traceback(capsys):
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logging.getLogger("fms.test").exception("job failed")

    out, err = capsys.readouterr()
    assert lines(out) == []
    (line,) = lines(err)
    assert line["msg"] == "job failed" and "RuntimeError: boom" in line["err"]
