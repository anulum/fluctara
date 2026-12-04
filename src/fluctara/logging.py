# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Logging
"""Structured logging configuration via structlog.

Call ``configure_logging()`` once at startup (before ``create_app()``).
All modules use ``structlog.get_logger()`` for structured output.

JSON format in production (FLUCTARA_LOG_FORMAT=json), console format in dev.
"""

from __future__ import annotations

import logging
import sys
from typing import cast

import structlog

from fluctara.config import log_format_json


def configure_logging(
    level: str = "INFO",
    json_format: bool | None = None,
) -> None:
    """Configure structlog + stdlib logging integration.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR).
        json_format: Force JSON output. If None, auto-detects from
            FLUCTARA_LOG_FORMAT env var (default: console for dev).
    """
    if json_format is None:
        json_format = log_format_json()

    log_level = getattr(logging, level.upper(), logging.INFO)

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.UnicodeDecoder(),
    ]

    if json_format:
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        # stdlib and uvicorn records are not structlog events. This chain gives
        # them the same processors, including a trace_id bound for the request.
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(log_level)

    # Quiet noisy libraries
    for name in ("uvicorn.access", "uvicorn.error", "httpcore", "httpx"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Get a structlog logger, optionally bound to a module name."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))
