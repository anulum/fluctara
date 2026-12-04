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
import sys

import pytest
import structlog

from fluctara.logging import configure_logging, get_logger


def test_configure_logging_console() -> None:
    configure_logging(level="DEBUG", json_format=False)
    root = logging.getLogger()
    assert root.level == logging.DEBUG
    assert len(root.handlers) >= 1


def test_configure_logging_json() -> None:
    configure_logging(level="INFO", json_format=True)
    root = logging.getLogger()
    assert root.level == logging.INFO


def test_get_logger_returns_bound_logger() -> None:
    configure_logging(json_format=False)
    log = get_logger("test.module")
    assert log is not None
    # Should not raise
    log.info("test message", key="value")


def test_get_logger_without_name() -> None:
    configure_logging(json_format=False)
    log = get_logger()
    assert log is not None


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
    """A stdlib logger, the kind uvicorn uses, gets the same trace id as structlog."""
    buffer = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buffer)
    configure_logging(level="INFO", json_format=True)
    structlog.contextvars.bind_contextvars(trace_id="0123456789abcdef0123456789abcdef")
    try:
        logging.getLogger("uvicorn.error").error("foreign line")
    finally:
        structlog.contextvars.unbind_contextvars("trace_id")
    record = json.loads(buffer.getvalue())
    assert record["trace_id"] == "0123456789abcdef0123456789abcdef"
    assert record["event"] == "foreign line"


def test_format_autodetects_console_when_env_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_LOG_FORMAT", raising=False)
    configure_logging(level="WARNING")
    log = get_logger("autodetect.console")
    log.warning("human readable")
    assert logging.getLogger().level == logging.WARNING
