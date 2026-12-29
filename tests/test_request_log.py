import json
import logging

from fastapi.testclient import TestClient

from marketsignal.web import request_log
from marketsignal.web.app import app
from marketsignal.web.request_log import JsonFormatter, configure_logging

client = TestClient(app)


def _request_records(caplog):
    return [
        r for r in caplog.records if r.name == "marketsignal.web" and r.getMessage() == "request"
    ]


def test_each_request_logs_one_structured_record(caplog):
    caplog.set_level(logging.INFO, logger="marketsignal.web")

    client.get("/how-it-works")

    (record,) = _request_records(caplog)
    assert record.levelno == logging.INFO
    assert record.fields["method"] == "GET"
    assert record.fields["path"] == "/how-it-works"
    assert record.fields["status"] == 200
    assert record.fields["duration_ms"] >= 0


def test_query_string_and_form_body_are_never_logged(caplog, monkeypatch, tmp_path):
    caplog.set_level(logging.DEBUG, logger="marketsignal.web")
    monkeypatch.setenv("MARKETSIGNAL_JOURNAL_DIR", str(tmp_path / "journal"))

    client.get("/app?ticker=SECRETTICKER")
    client.post("/journal/add", data={"ticker": "MSFT", "note": "very private note"})

    logged = " ".join(JsonFormatter().format(r) for r in _request_records(caplog))
    assert "SECRETTICKER" not in logged
    assert "very private note" not in logged
    assert '"path": "/journal/add"' in logged


def test_static_assets_log_at_debug_only(caplog):
    caplog.set_level(logging.INFO, logger="marketsignal.web")

    client.get("/static/style.css")

    assert _request_records(caplog) == []


def test_error_statuses_are_logged_with_their_status(caplog):
    caplog.set_level(logging.INFO, logger="marketsignal.web")

    client.get("/no-such-page")

    (record,) = _request_records(caplog)
    assert record.fields["status"] == 404


def test_json_formatter_emits_one_parseable_line_with_fields():
    record = logging.LogRecord("marketsignal.web", logging.INFO, __file__, 1, "request", None, None)
    record.fields = {"path": "/assess", "status": 200}

    line = JsonFormatter().format(record)

    assert "\n" not in line
    parsed = json.loads(line)
    assert parsed["event"] == "request"
    assert parsed["level"] == "INFO"
    assert parsed["path"] == "/assess"
    assert parsed["status"] == 200


def test_configure_logging_is_idempotent_and_reads_the_level(monkeypatch):
    root = logging.getLogger("marketsignal")
    saved = (root.level, list(root.handlers), root.propagate)
    try:
        monkeypatch.setenv("MARKETSIGNAL_LOG_LEVEL", "warning")
        configure_logging()
        configure_logging()

        marked = [h for h in root.handlers if getattr(h, request_log._HANDLER_MARKER, False)]
        assert len(marked) == 1
        assert root.level == logging.WARNING
    finally:
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]
        root.propagate = saved[2]
