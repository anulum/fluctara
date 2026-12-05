# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Logging
"""Structured logging configuration via structlog.

``create_app`` calls ``configure_logging``. Uvicorn may already have installed
its own handlers. This function takes those loggers over so they use the same
formatter. Modules call ``structlog.get_logger()`` at import; the processor
chain is bound on the first log, which is after this configuration.

JSON format in production (FLUCTARA_LOG_FORMAT=json), console format in dev.
"""

from __future__ import annotations

import logging
import sys
from typing import cast

import structlog

from fluctara.config import log_format_json

# The name of the root handler ``configure_logging`` installs, so a later call replaces it.
_ROOT_HANDLER_NAME = "fluctara"


def configure_logging(
    level: str = "INFO",
    json_format: bool | None = None,
) -> None:
    """Configure structlog and the stdlib loggers, including uvicorn's.

    Uvicorn applies its logging config before the application factory runs.
    That config puts a stderr handler on the ``uvicorn`` logger and sets
    ``propagate`` false, so ``uvicorn.error`` never reaches the root
    formatter and a bound trace id is dropped. This clears the handlers on
    ``uvicorn``, ``uvicorn.error``, and ``uvicorn.access`` and turns
    propagation back on. ``uvicorn.error`` and ``uvicorn.access`` stay at
    WARNING, as do ``httpcore`` and ``httpx``.

    On the root logger it replaces only the handler an earlier call installed,
    so calling it again does not duplicate output. Handlers that other code put
    on the root logger are kept.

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
    handler.set_name(_ROOT_HANDLER_NAME)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    # Replace only the handler an earlier call installed. A handler someone else put on
    # the root logger, such as a test's log capture or an exporter, keeps receiving records.
    for installed in [h for h in root.handlers if h.get_name() == _ROOT_HANDLER_NAME]:
        root.removeHandler(installed)
    root.addHandler(handler)
    root.setLevel(log_level)

    # Uvicorn's own handlers would swallow foreign records before this formatter.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        foreign = logging.getLogger(name)
        foreign.handlers.clear()
        foreign.propagate = True
    for name in ("uvicorn.access", "uvicorn.error", "httpcore", "httpx"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Get a structlog logger, optionally bound to a module name."""
    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))
