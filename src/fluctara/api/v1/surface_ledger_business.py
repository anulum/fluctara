# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Business API registration records
"""Classified business and platform registrations and their retained consumer contracts.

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

BUSINESS_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.enterprisecompat",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Replace the unavailable enterprise status alias only after the "
            "selected organisation/service capability exists in the app. Use "
            "the canonical account/membership/integration authorities; no "
            "HIPAA, EHR or telehealth capability follows from a status route."
        ),
    ),
    _R(
        "fluctara.api.v1.cloudcompat",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge account session metadata, backups and shared-protocol "
            "ratings with canonical account/sync/library stores. Finish "
            "bounded durable backup/restore and one-rating-per-account flows; "
            "cloud is not a second identity system."
        ),
    ),
    _R(
        "fluctara.api.v1.globalcompat",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the operator "
            "region/compliance/residency/partner/deployment register with the "
            "canonical regulatory reference workflow. Declared evidence and "
            "recorded deployments are not independent compliance or live "
            "deployment proof."
        ),
    ),
    _R(
        "fluctara.api.v1.tenantcompat",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge tenant/membership/branding/domain/audit records into the "
            "canonical organisation model and /api/v1/multitenant. Complete "
            "actual scoped roles, usage accounting and verified domain "
            "lifecycle; missing usage is unknown rather than zero."
        ),
    ),
    _R(
        "fluctara.api.v1.sdkcompat",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge branding/licence/provider/widget records with the "
            "approved partner/developer programme on existing "
            "account/membership authorities. Finish credentials that "
            "authenticate, actual player embedding and metered usage; "
            "reference embeds are not deployed widgets."
        ),
    ),
    _R(
        "fluctara.api.v1.integration_contracts",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.DEVELOPMENT}),
        (
            "Owner-managed service contract and local consumer fixtures; no "
            "external connector is active."
        ),
    ),
    _R(
        "fluctara.api.v1.operations",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.SERVER_ONLY,
        frozenset({_C.OPERATOR}),
        (
            "Operator-only signals, incidents, dashboard and reconciliation; "
            "every route requires the operator role."
        ),
    ),
    _R(
        "fluctara.api.v1.hub",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring the approved partner register, webhook configuration and "
            "integration templates into the partner programme. Finish real "
            "signed delivery/retry/idempotency and existing credential "
            "custody; configured hooks do not prove an active integration."
        ),
    ),
    _R(
        "fluctara.api.v1.multitenant",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted organisations/members/roles, usage and audit into "
            "the common business/account model. Complete authorised membership "
            "and measured tenant attribution; manually recorded usage is "
            "distinct from observed enforcement."
        ),
    ),
    _R(
        "fluctara.api.v1.expansion",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Integrate declared audio/session controls and reported "
            "pain/anxiety observations with the source-labelled "
            "practice/research workflow. Retain clinical positioning and "
            "qualification; a recipe or reported score does not establish "
            "treatment effect."
        ),
    ),
    _R(
        "fluctara.api.v1.sdk",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge white-label "
            "organisations/clinicians/patients/licences/widgets and usage with "
            "the approved partner programme. Finish a real embeddable player, "
            "credential authentication and billing/metering; reference embed "
            "code is not deployed output."
        ),
    ),
    _R(
        "fluctara.api.v1.globalexp",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge region/framework/residency/partner/document/deployment "
            "records into a source-labelled regulatory/operator reference "
            "workflow. Keep declarations distinct from actual deployment and "
            "external compliance qualification."
        ),
    ),
    _R(
        "fluctara.api.v1.enterprise",
        "router",
        _A.BUSINESS_AND_PLATFORM,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring owned organisations/providers/telehealth/EHR records into "
            "Enterprise using the common account/service model. Finish actual "
            "external EHR/telehealth paths and qualification; stored "
            "organisations or checklist/BAA metadata are not compliance "
            "evidence."
        ),
    ),
)
"""Complete business and platform registration classification."""
