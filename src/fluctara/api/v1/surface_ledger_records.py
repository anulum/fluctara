# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — API Surface Ledger Records
"""Complete classified catalogue of registered and server-level routes.

Each product area owns its cohesive registration records. This module combines
those immutable catalogues and owns the server-level records and measured
pending ceiling. Route mounting order remains in :mod:`fluctara.api.v1.registry`.
An IN_APP record proves only client reach; a classification never qualifies
an operation, publishes a replacement or authorises deletion of its old route.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import ServerRouteRecord as _S
from fluctara.api.v1.surface_ledger import SurfaceConsumer as _C
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D
from fluctara.api.v1.surface_ledger_accounts import ACCOUNT_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_business import BUSINESS_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_community import COMMUNITY_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_devices import DEVICES_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_immersive import IMMERSIVE_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_insight import INSIGHT_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_platform import PLATFORM_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_practice import PRACTICE_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_research import RESEARCH_REGISTRATION_RECORDS
from fluctara.api.v1.surface_ledger_wellness import WELLNESS_REGISTRATION_RECORDS

REGISTRATION_RECORDS: tuple[_R, ...] = (
    *PRACTICE_REGISTRATION_RECORDS,
    *WELLNESS_REGISTRATION_RECORDS,
    *INSIGHT_REGISTRATION_RECORDS,
    *DEVICES_REGISTRATION_RECORDS,
    *COMMUNITY_REGISTRATION_RECORDS,
    *IMMERSIVE_REGISTRATION_RECORDS,
    *RESEARCH_REGISTRATION_RECORDS,
    *BUSINESS_REGISTRATION_RECORDS,
    *ACCOUNT_REGISTRATION_RECORDS,
    *PLATFORM_REGISTRATION_RECORDS,
)
"""Every lazy-router registration, grouped by its product area."""

SERVER_ROUTE_RECORDS: tuple[_S, ...] = (
    _S(
        "/",
        _A.PLATFORM,
        _D.RETIRE,
        frozenset(),
        "Redirects to the legacy static dashboard; goes with the dashboard once every "
        "capability is in the app.",
    ),
    _S(
        "/static/{path:path}",
        _A.PLATFORM,
        _D.RETIRE,
        frozenset(),
        "Legacy static dashboard and its WebAssembly build; retired once every capability is in "
        "the app.",
    ),
    _S(
        "/health",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.PLATFORM_PROBE}),
        "Legacy service health report.",
    ),
    _S(
        "/live",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.PLATFORM_PROBE}),
        "Process liveness without dependency checks.",
    ),
    _S(
        "/ready",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.PLATFORM_PROBE}),
        "Container and deploy readiness probe for configured dependencies.",
    ),
    _S(
        "/metrics",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.OPERATOR}),
        "Prometheus exposition, mounted only when metrics are enabled.",
        conditional=True,
    ),
    _S(
        "/openapi.json",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.DEVELOPMENT}),
        "API schema, mounted outside production only.",
        conditional=True,
    ),
    _S(
        "/docs",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.DEVELOPMENT}),
        "Interactive API documentation, mounted outside production only.",
        conditional=True,
    ),
    _S(
        "/docs/oauth2-redirect",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.DEVELOPMENT}),
        "OAuth redirect page of the interactive documentation, outside production only.",
        conditional=True,
    ),
    _S(
        "/redoc",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.DEVELOPMENT}),
        "Reference API documentation, mounted outside production only.",
        conditional=True,
    ),
)
"""Ledger records for routes the server mounts outside the registry."""

TRIAGE_PENDING_CEILING = 0
"""No current registration remains unclassified; new mounts still require a record."""
