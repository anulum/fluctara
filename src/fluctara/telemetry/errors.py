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

try:
    import sentry_sdk

    HAS_SENTRY = True
except ImportError:
    HAS_SENTRY = False

#: Errors only by default; request tracing lives in the OpenTelemetry subsystem.
DEFAULT_TRACES_SAMPLE_RATE = 0.0


def init_error_tracking(
    dsn: str | None,
    *,
    environment: str = "production",
    traces_sample_rate: float = DEFAULT_TRACES_SAMPLE_RATE,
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
    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
    )
    return True
