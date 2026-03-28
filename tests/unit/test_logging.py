# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import logging

from fluctara.logging import configure_logging, get_logger


def test_configure_logging_console():
    configure_logging(level="DEBUG", json_format=False)
    root = logging.getLogger()
    assert root.level == logging.DEBUG
    assert len(root.handlers) >= 1


def test_configure_logging_json():
    configure_logging(level="INFO", json_format=True)
    root = logging.getLogger()
    assert root.level == logging.INFO


def test_get_logger_returns_bound_logger():
    configure_logging(json_format=False)
    log = get_logger("test.module")
    assert log is not None
    # Should not raise
    log.info("test message", key="value")


def test_get_logger_without_name():
    configure_logging(json_format=False)
    log = get_logger()
    assert log is not None


def test_noisy_loggers_silenced():
    configure_logging()
    uv = logging.getLogger("uvicorn.access")
    assert uv.level >= logging.WARNING
