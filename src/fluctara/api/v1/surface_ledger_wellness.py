# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness API registration records
"""Classified wellness registrations and their retained consumer contracts.

Disposition records are construction/consumer decisions, not evidence that a
capability is wired, medically validated or deployed. Route order remains in
:mod:`fluctara.api.v1.registry`; unconsumed operations inside IN_APP records
retain their own completion and qualification requirements.
"""

from __future__ import annotations

from fluctara.api.v1.surface_ledger import ProductArea as _A
from fluctara.api.v1.surface_ledger import RegistrationRecord as _R
from fluctara.api.v1.surface_ledger import SurfaceDisposition as _D

WELLNESS_REGISTRATION_RECORDS: tuple[_R, ...] = (
    _R(
        "fluctara.api.v1.coachcompat",
        "router_v2",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify both recommendation/history/plan interfaces with "
            "caller-owned coaching and completed-session records. Show "
            "editorial ranks and mean reported ratings as their actual "
            "methods; complete the app goal/rating/history/weekly-plan "
            "workflow."
        ),
    ),
    _R(
        "fluctara.api.v1.coachcompat",
        "router_v3",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify both recommendation/history/plan interfaces with "
            "caller-owned coaching and completed-session records. Show "
            "editorial ranks and mean reported ratings as their actual "
            "methods; complete the app goal/rating/history/weekly-plan "
            "workflow."
        ),
    ),
    _R(
        "fluctara.api.v1.wellnessaicompat",
        "router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge wellness check-ins, metric directions and labelled "
            "suggestions with /api/v1/wellnessai and existing mood records. "
            "Keep crisis scoring refused and distinguish fixed-weight rules "
            "from learned or clinical predictions."
        ),
    ),
    _R(
        "fluctara.api.v1.therapycompat",
        "router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Unify sourced questionnaires, caller mood/journal/exercise "
            "records and licensed scoring with the canonical Wellness "
            "workflow. Retain locale crisis support and positioning/licence "
            "gates; templated conversation is not therapy or a clinical "
            "assessment."
        ),
    ),
    _R(
        "fluctara.api.v1.gamificationcompat",
        "router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge the old progression/challenge/unlock interfaces with "
            "/api/v1/rewards and server-recorded outcomes. Preserve balances "
            "and earned provenance, mutual/opt-in social flows and actual "
            "partner agreements; catalogue vouchers are not redeemable "
            "benefits."
        ),
    ),
    _R(
        "fluctara.api.v1.progress",
        "router",
        _A.WELLNESS,
        _D.IN_APP,
        frozenset(),
        (
            "The account-owned progress overview consumes all three "
            "summary/achievement/level reads. Server-timed rewards are "
            "separate from explicitly reported analytics and goal progress; "
            "the latest 100-record window is disclosed without a calendar "
            "filter or a health-efficacy claim."
        ),
    ),
    _R(
        "fluctara.api.v1.braincoach",
        "coach_router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge persisted coaching conversations/debrief and declared "
            "dose-response guidance with the Wellness coaching workflow. "
            "Separate caller metrics, templates and uncalibrated population "
            "priors; a debrief does not establish personal readiness or "
            "therapy."
        ),
    ),
    _R(
        "fluctara.api.v1.therapy",
        "router",
        _A.WELLNESS,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.health_data",
        "router",
        _A.WELLNESS,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.withings",
        "router",
        _A.WELLNESS,
        _D.PORT,
        reason="Link Withings and import consented observations from the tracker.",
    ),
    _R(
        "fluctara.api.v1.polar",
        "router",
        _A.WELLNESS,
        _D.PORT,
        reason="Link Polar and import consented observations from the tracker.",
    ),
    _R(
        "fluctara.api.v1.whoop",
        "router",
        _A.WELLNESS,
        _D.PORT,
        reason="Link WHOOP and import consented observations from the tracker.",
    ),
    _R(
        "fluctara.api.v1.oura",
        "router",
        _A.WELLNESS,
        _D.PORT,
        reason="Link Oura and import consented observations from the tracker.",
    ),
    _R(
        "fluctara.api.v1.google_health",
        "router",
        _A.WELLNESS,
        _D.PORT,
        reason="Add Google Health linking and manual sync to the tracker.",
    ),
    _R(
        "fluctara.api.v1.schedule",
        "router",
        _A.WELLNESS,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.rewards",
        "router",
        _A.WELLNESS,
        _D.IN_APP,
    ),
    _R(
        "fluctara.api.v1.wellnessai",
        "router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Bring persisted check-ins, direction-aware trends and declared "
            "fixed-weight suggestions into Wellness. Keep crisis scoring "
            "refused and clinical/risk positioning separate; enough recorded "
            "values do not make a rule a learned or validated model."
        ),
    ),
    _R(
        "fluctara.api.v1.personalization",
        "router",
        _A.WELLNESS,
        _D.FINISH_THEN_PORT,
        frozenset(),
        (
            "Converge persisted profiles/preferences/contraindication flags "
            "and sourced questionnaires with account and Wellness workflows. "
            "Preserve declared rules/licence/clinical boundaries; saved "
            "contraindication data is not automated medical eligibility."
        ),
    ),
)
"""Complete wellness registration classification."""
