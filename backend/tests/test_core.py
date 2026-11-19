import json
import logging

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import JsonFormatter, bind_log_context, configure_logging, get_logger


def _settings(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Settings(_env_file=None)


def test_settings_defaults(monkeypatch):
    s = _settings(monkeypatch)
    assert s.PORT == 8000
    assert "http://localhost:5173" in s.CORS_ORIGINS


def test_settings_legacy_env_names_and_csv_origins(monkeypatch):
    s = _settings(monkeypatch, EAOS_PORT="9001", CORS_ORIGINS="http://a.test, http://b.test", LOG_LEVEL="debug")
    assert s.PORT == 9001
    assert s.CORS_ORIGINS == ["http://a.test", "http://b.test"]
    assert s.LOG_LEVEL == "DEBUG"


def test_settings_weights_must_sum_to_one(monkeypatch):
    with pytest.raises(ValidationError, match="sum to 1.0"):
        _settings(monkeypatch, WEIGHT_CAPABILITY="0.9")


def test_json_logging_includes_bound_context(capsys):
    configure_logging("INFO", "json")
    log = get_logger("app.tests")
    with bind_log_context(run_id="r-1"):
        log.info("hello", extra={"task_id": "t-1"})
    log.info("outside")
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert lines[0]["msg"] == "hello"
    assert lines[0]["run_id"] == "r-1" and lines[0]["task_id"] == "t-1"
    assert lines[0]["logger"] == "eaos.tests"
    assert "run_id" not in lines[1]
    configure_logging("INFO", "text")


def test_json_formatter_handles_exceptions():
    try:
        raise ValueError("boom")
    except ValueError:
        record = logging.LogRecord("eaos.x", logging.ERROR, __file__, 1, "failed", None, None)
        import sys
        record.exc_info = sys.exc_info()
    record.eaos_context = {}
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exc"]
