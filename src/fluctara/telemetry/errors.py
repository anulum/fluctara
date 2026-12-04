# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sentry Error Tracking
"""Sentry error tracking, initialised only when a DSN is configured.

Wires the Sentry SDK to capture unhandled exceptions from the request path. It
is a no-op unless both the SDK is installed and a DSN is configured
(``FLUCTARA_SENTRY_DSN``), so the default install sends nothing and needs no
network. Initialisation is a process-global side effect performed once from the
app factory, with ``send_default_pii`` forced off — a health platform must never
ship user personal data to an error sink. Distributed tracing is deliberately
left disabled here; it is the separate OpenTelemetry subsystem.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from sentry_sdk._types import Event

try:
    import sentry_sdk

    HAS_SENTRY = True
except ImportError:
    HAS_SENTRY = False

#: Errors only by default; request tracing lives in the OpenTelemetry subsystem.
DEFAULT_TRACES_SAMPLE_RATE = 0.0
_EXCEPTION_TYPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,100}$")
_GROUP_EXCEPTION_TYPES = frozenset({"ExceptionGroup", "BaseExceptionGroup"})
_GENERIC_EXCEPTION_TYPE = "ApplicationError"
_FIXED_DESCRIPTION = "An application error was recorded."
_DEPLOYMENT_ENVIRONMENTS = frozenset({"production", "development"})


def allowlisted_sentry_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """Return the one error item the Sentry decision allows.

    The original message, request, user, stack and headers are dropped, so an
    email address or token in those fields cannot leave the process.
    """
    del hint
    raw = event
    type_name = _GENERIC_EXCEPTION_TYPE
    exception = raw.get("exception")
    if isinstance(exception, dict):
        values = exception.get("values")
        if isinstance(values, list):
            # Sentry lists chained exceptions oldest first. A route error is
            # wrapped in ExceptionGroup by BaseHTTPMiddleware; the last value
            # that is not that wrapper is the one the route raised.
            for item in values:
                if not isinstance(item, dict):
                    continue
                raw_type = item.get("type")
                if (
                    isinstance(raw_type, str)
                    and raw_type not in _GROUP_EXCEPTION_TYPES
                    and _EXCEPTION_TYPE.fullmatch(raw_type)
                ):
                    type_name = raw_type
    environment = raw.get("environment")
    if environment not in _DEPLOYMENT_ENVIRONMENTS:
        environment = "production"
    return {
        "event_id": raw.get("event_id"),
        "timestamp": raw.get("timestamp"),
        "platform": "python",
        "level": "error",
        "environment": environment,
        "fingerprint": [type_name],
        "exception": {"values": [{"type": type_name, "value": _FIXED_DESCRIPTION}]},
    }


def _before_send(event: Event, hint: dict[str, Any]) -> Event:
    """Adapt the allowlist to the SDK's event type.

    The type name is quoted so this runs without importing ``Event``.
    """
    return cast("Event", allowlisted_sentry_event(cast(dict[str, Any], event), hint))


def init_error_tracking(
    dsn: str | None,
    *,
    environment: str = "production",
    traces_sample_rate: float = DEFAULT_TRACES_SAMPLE_RATE,
    transport: Any = None,
) -> bool:
    """Initialise Sentry when the SDK is present and a DSN is configured.

    Parameters
    ----------
    dsn:
        The Sentry DSN. A falsy value skips initialisation.
    environment:
        Deployment environment tag attached to captured events.
    traces_sample_rate:
        Fraction of transactions to sample for performance tracing. Defaults to
        ``0.0`` (error capture only).

    Returns
    -------
    bool
        ``True`` when Sentry was initialised, ``False`` when skipped (the SDK is
        absent or no DSN was given).
    """
    if not HAS_SENTRY or not dsn:
        return False
    options: dict[str, Any] = {
        "dsn": dsn,
        "environment": environment,
        "traces_sample_rate": traces_sample_rate,
        "send_default_pii": False,
        "trace_propagation_targets": [],
        "include_local_variables": False,
        "max_request_body_size": "never",
        "before_send": _before_send,
    }
    if transport is not None:
        options["transport"] = transport
    sentry_sdk.init(**options)
    return True
