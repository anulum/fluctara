# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Logging

from __future__ import annotations

import io
import json
import logging
import logging.config
import sys
from typing import Any, TypedDict

import pytest
import structlog
from uvicorn.config import LOGGING_CONFIG

from fluctara.logging import configure_logging, get_logger

#: Loggers uvicorn's dictConfig owns. ``uvicorn`` keeps a stderr handler and
#: sets ``propagate`` false, so a record never reaches the root formatter.
_FOREIGN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


class _LoggerSnapshot(TypedDict):
    handlers: list[logging.Handler]
    level: int
    propagate: bool


class _LoggingSnapshot(TypedDict):
    root_handlers: list[logging.Handler]
    root_level: int
    loggers: dict[str, _LoggerSnapshot]
    processors: list[Any]
    wrapper_class: Any
    context_class: Any
    logger_factory: Any
    cache_logger_on_first_use: bool
    configured: bool


def _snapshot_logging() -> _LoggingSnapshot:
    """Copy the stdlib and structlog configuration this process is using."""
    root = logging.getLogger()
    config = structlog.get_config()
    return {
        "root_handlers": list(root.handlers),
        "root_level": root.level,
        "loggers": {
            name: {
                "handlers": list(logging.getLogger(name).handlers),
                "level": logging.getLogger(name).level,
                "propagate": logging.getLogger(name).propagate,
            }
            for name in _FOREIGN_LOGGERS
        },
        "processors": list(config["processors"]),
        "wrapper_class": config["wrapper_class"],
        "context_class": config["context_class"],
        "logger_factory": config["logger_factory"],
        "cache_logger_on_first_use": bool(config["cache_logger_on_first_use"]),
        "configured": structlog.is_configured(),
    }


def _restore_logging(saved: _LoggingSnapshot) -> None:
    """Put back the logging configuration captured before a test."""
    root = logging.getLogger()
    root.handlers[:] = saved["root_handlers"]
    root.setLevel(saved["root_level"])
    for name, state in saved["loggers"].items():
        logger = logging.getLogger(name)
        logger.handlers[:] = state["handlers"]
        logger.setLevel(state["level"])
        logger.propagate = state["propagate"]
    if saved["configured"]:
        structlog.configure(
            processors=saved["processors"],
            wrapper_class=saved["wrapper_class"],
            context_class=saved["context_class"],
            logger_factory=saved["logger_factory"],
            cache_logger_on_first_use=saved["cache_logger_on_first_use"],
        )
    else:
        structlog.reset_defaults()


def test_configure_logging_console() -> None:
    configure_logging(level="DEBUG", json_format=False)
    root = logging.getLogger()
    assert root.level == logging.DEBUG
    assert len(root.handlers) >= 1


def test_configure_logging_json() -> None:
    configure_logging(level="INFO", json_format=True)
    root = logging.getLogger()
    assert root.level == logging.INFO


def test_get_logger_returns_bound_logger(capsys: pytest.CaptureFixture[str]) -> None:
    """Named logging emits the actual structured event, level, caller name and bound field."""
    configure_logging(json_format=True)
    log = get_logger("test.module")
    log.info("test message", key="value")
    output = capsys.readouterr().out
    assert output.strip()
    payload = json.loads(output)
    assert payload["event"] == "test message"
    assert payload["logger"] == "test.module"
    assert payload["level"] == "info"
    assert payload["key"] == "value"


def test_get_logger_without_name(capsys: pytest.CaptureFixture[str]) -> None:
    """An unnamed logger emits usable structured output with its actual inferred logger name."""
    configure_logging(json_format=True)
    log = get_logger()
    log.info("unnamed message", component="runtime")
    output = capsys.readouterr().out
    assert output.strip()
    payload = json.loads(output)
    assert payload["event"] == "unnamed message"
    assert payload["level"] == "info"
    assert payload["component"] == "runtime"
    assert isinstance(payload["logger"], str)
    assert payload["logger"]


def test_noisy_loggers_silenced() -> None:
    configure_logging()
    uv = logging.getLogger("uvicorn.access")
    assert uv.level >= logging.WARNING


def test_format_autodetects_json_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """With ``json_format=None`` the renderer is taken from FLUCTARA_LOG_FORMAT."""
    monkeypatch.setenv("FLUCTARA_LOG_FORMAT", "json")
    # No explicit json_format → config.log_format_json() decides; must not raise.
    configure_logging(level="INFO")
    log = get_logger("autodetect.json")
    log.info("structured")
    assert logging.getLogger().level == logging.INFO


def test_foreign_logger_carries_the_bound_trace_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """A uvicorn error line is JSON with the bound trace id after configuration.

    Production runs ``uvicorn fluctara.server:create_app --factory``. Uvicorn
    installs a stderr handler and stops propagation before ``create_app`` calls
    ``configure_logging``. This test applies that config first, in every order.
    The assertion fails if ``configure_logging`` leaves the stderr handler in
    place. The previous loggers and the structlog chain are restored.
    """
    saved = _snapshot_logging()
    buffer = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buffer)
    try:
        structlog.reset_defaults()
        logging.config.dictConfig(LOGGING_CONFIG)
        configure_logging(level="INFO", json_format=True)
        structlog.contextvars.bind_contextvars(trace_id="0123456789abcdef0123456789abcdef")
        logging.getLogger("uvicorn.error").error("foreign line")
        record = json.loads(buffer.getvalue())
        assert record["trace_id"] == "0123456789abcdef0123456789abcdef"
        assert record["event"] == "foreign line"
        assert logging.getLogger("uvicorn").handlers == []
        assert logging.getLogger("uvicorn").propagate is True
        assert logging.getLogger("uvicorn.error").level == logging.WARNING
    finally:
        structlog.contextvars.unbind_contextvars("trace_id")
        _restore_logging(saved)


def test_configuration_keeps_root_handlers_it_did_not_install() -> None:
    """A second configuration replaces its own handler and keeps everyone else's.

    A test's log capture is such a handler: ``create_app`` configures logging,
    and a capture installed before it must still receive the records after it.
    """
    saved = _snapshot_logging()
    root = logging.getLogger()
    received: list[str] = []

    class _Collector(logging.Handler):
        """A handler other code installed on the root logger, as a log capture is."""

        def emit(self, record: logging.LogRecord) -> None:
            """Keep the message of every record that reaches this handler."""
            received.append(record.getMessage())

    foreign = _Collector(level=logging.INFO)
    try:
        root.addHandler(foreign)
        configure_logging(level="INFO", json_format=True)
        configure_logging(level="INFO", json_format=True)
        logging.getLogger("fluctara.test").info("after configuration")

        assert foreign in root.handlers
        assert received == ["after configuration"]
        assert [h.get_name() for h in root.handlers].count("fluctara") == 1
    finally:
        _restore_logging(saved)


def test_format_autodetects_console_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_LOG_FORMAT", raising=False)
    configure_logging(level="WARNING")
    log = get_logger("autodetect.console")
    log.warning("human readable")
    assert logging.getLogger().level == logging.WARNING
