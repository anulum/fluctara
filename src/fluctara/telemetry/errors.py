# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sentry Error Tracking
"""Sentry error tracking, initialised only when a DSN is configured.

Wires the Sentry 3 SDK to capture unhandled exceptions from the request path. It
is a no-op unless both the SDK is installed and a DSN is configured
(``FLUCTARA_SENTRY_DSN``), so the default install sends nothing and needs no
network. Initialisation is a process-global side effect performed once from the
app factory with every ``data_collection`` category disabled, stack locals and
source context off, explicit FastAPI/Starlette integrations only, and Sentry
logs, metrics, spans and check-ins discarded — a health platform must never ship
user personal data to an error sink. Distributed tracing stays exclusively in
the separate OpenTelemetry subsystem.
"""

from __future__ import annotations

import copy
import re
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from sentry_sdk._types import DataCollectionUserOptions, Event

if TYPE_CHECKING:
    import sentry_sdk
else:
    try:
        import sentry_sdk
    except ImportError:
        sentry_sdk = None

HAS_SENTRY = sentry_sdk is not None

#: Errors only by default; request tracing lives in the OpenTelemetry subsystem.
DEFAULT_TRACES_SAMPLE_RATE = 0.0
_EXCEPTION_TYPE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,100}$")
_GROUP_EXCEPTION_TYPES = frozenset({"ExceptionGroup", "BaseExceptionGroup"})
_GENERIC_EXCEPTION_TYPE = "ApplicationError"
_FIXED_DESCRIPTION = "An application error was recorded."
_DEPLOYMENT_ENVIRONMENTS = frozenset({"production", "development"})

#: Sentry 3 ``data_collection`` profile that disables every personal-data category.
RESTRICTED_DATA_COLLECTION: DataCollectionUserOptions = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": False,
    "frame_context_lines": 0,
}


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


def _drop_signal(item: Any, hint: dict[str, Any]) -> None:
    """Discard non-error Sentry signals (logs, metrics, spans, check-ins)."""
    del item, hint
    return None


def init_error_tracking(
    dsn: str | None,
    *,
    environment: str = "production",
    traces_sample_rate: float = DEFAULT_TRACES_SAMPLE_RATE,
    transport: Any = None,
) -> bool:
    """Initialise Sentry 3 when the SDK is present and a DSN is configured.

    Configures :data:`RESTRICTED_DATA_COLLECTION`, disables stack attachment,
    local variables, source context, breadcrumbs, default/auto-enabling
    integrations, tracing propagation, sessions and client reports, enables only
    the explicit Starlette and FastAPI integrations, applies the allowlisted
    error filter, and discards Sentry log, metric, span and check-in signals.

    Parameters
    ----------
    dsn : str | None
        The Sentry DSN. A falsy value skips initialisation.
    environment : str
        Deployment environment tag attached to captured events.
    traces_sample_rate : float
        Fraction of transactions to sample for performance tracing. Defaults to
        ``0.0`` (error capture only).
    transport : Any
        Delivery mechanism for error reports.

    Returns
    -------
    bool
        ``True`` when Sentry was initialised, ``False`` when skipped (the SDK is
        absent or no DSN was given).
    """
    if not HAS_SENTRY or not dsn:
        return False
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.starlette import StarletteIntegration

    options: dict[str, Any] = {
        "dsn": dsn,
        "environment": environment,
        "traces_sample_rate": traces_sample_rate,
        "trace_propagation_targets": [],
        "data_collection": copy.deepcopy(RESTRICTED_DATA_COLLECTION),
        "attach_stacktrace": False,
        "max_request_body_size": "never",
        "max_breadcrumbs": 0,
        "default_integrations": False,
        "auto_enabling_integrations": False,
        "auto_session_tracking": False,
        "send_client_reports": False,
        "enable_db_query_source": False,
        "enable_http_request_source": False,
        "integrations": [StarletteIntegration(), FastApiIntegration()],
        "before_send": _before_send,
        "before_send_log": _drop_signal,
        "before_send_metric": _drop_signal,
        "before_send_span": _drop_signal,
        "before_send_check_in": _drop_signal,
    }
    if transport is not None:
        options["transport"] = transport
    sentry_sdk.init(**options)
    return True
