# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Platform API registration records
"""Classified platform registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceConsumer as _C
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

PLATFORM_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.localizationcompat",
        "router",
        _A.PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify translations, formatting and caller accessibility/locale "
            "preferences with /api/v1/i18n and the account profile. A page "
            "accessibility audit requires an actual browser/rule runner, not "
            "reference metadata."
        ),
    ),
    _R(
        "fluctara.api.v1.featurestatuscompat",
        "router",
        _A.PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge compatibility prefix probes with the canonical "
            "capability catalogue. Preserve the distinction between mounted "
            "routes and qualified device/provider availability; retain probe "
            "aliases until their clients migrate."
        ),
    ),
    _R(
        "fluctara.api.v1.monitoringcompat",
        "router",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.OPERATOR}),
        (
            "Operator metrics and process-log refusals belong to server "
            "operation, with health readback available to authenticated "
            "callers. Keep actual Prometheus/service-health provenance and "
            "explicit absence; no customer app screen is required."
        ),
    ),
    _R(
        "fluctara.api.v1.public_statistics",
        "router",
        _A.PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.WEBSITE}),
        (
            "The website's statistics line reads the newest daily snapshot: "
            "the number of registered accounts outside the team and its date. "
            "No account is needed and no personal data is returned; the app "
            "has no screen for it."
        ),
    ),
    _R(
        "fluctara.api.v1.i18ncompat",
        "router",
        _A.PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge translation/formatting/accessibility profiles with "
            "/api/v1/i18n and caller preferences. Keep referenced ARIA/CSS "
            "separate from a measured WCAG audit, which requires an actual "
            "page/rule runner."
        ),
    ),
    _R(
        "fluctara.api.v1.i18n",
        "router",
        _A.PLATFORM,
        _D.IN_APP,
    ),
    _R(
        "fluctara.ws.compat",
        "router",
        _A.PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the authenticated biometrics/audio/adaptation aliases "
            "with their canonical websocket owners. Preserve declared "
            "simulator provenance and actual command authority; keep "
            "standalone paths until complete app replacement and "
            "external-client retirement evidence exist."
        ),
    ),
)
"""Complete platform registration classification."""
