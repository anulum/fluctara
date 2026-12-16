# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fail-closed eligibility for personal experiment assignments
"""Resolve and re-check exact catalogue, qualification, and outcome inputs."""

from __future__ import annotations

from fluctara.contracts.outcome_registry import EndpointPurpose, OutcomeRegistryRevision
from fluctara.contracts.programme_catalogue import ProgrammeLifecycle
from fluctara.contracts.qualification import QualificationStatus
from fluctara.contracts.self_tracking_study import (
    FrozenOutcomeRegistry,
    FrozenProgramme,
    ProgrammeSelection,
    StudyProtocol,
)
from fluctara.outcomes.registry import OutcomeRegistry
from fluctara.programmes.store import (
    ProgrammeConflictError,
    ProgrammeNotFoundError,
    ProgrammeStore,
)
from fluctara.qualification.registry import (
    QualificationConflictError,
    QualificationNotFoundError,
    QualificationRegistry,
)


class StudyEligibilityError(RuntimeError):
    """A requested package, measure, or safety record is not eligible."""


def resolve_programme(
    owner_id: str,
    selection: ProgrammeSelection,
    programmes: ProgrammeStore,
    qualifications: QualificationRegistry,
) -> FrozenProgramme:
    """Resolve one exact active programme with a current qualified claim."""

    version = programmes.get_version(owner_id, selection.programme_id, selection.version)
    if version.lifecycle is not ProgrammeLifecycle.ACTIVE:
        raise StudyEligibilityError("programme version is not active")
    claim = qualifications.get_claim(owner_id, selection.qualification_id)
    if claim.status is not QualificationStatus.QUALIFIED:
        raise StudyEligibilityError("programme qualification is not currently qualified")
    if (
        claim.target.protocol_id != selection.programme_id
        or claim.target.protocol_version != selection.version
    ):
        raise StudyEligibilityError("qualification does not match the exact programme version")
    return FrozenProgramme(
        programme_id=version.programme_id,
        version=version.version,
        name=version.name,
        content_sha256=version.content_sha256,
        qualification_id=claim.qualification_id,
        qualification_version=claim.version,
        qualification_sha256=claim.claim_sha256,
    )


def resolve_outcome(
    owner_id: str,
    registry_id: str,
    primary_outcome_id: str,
    outcomes: OutcomeRegistry,
) -> FrozenOutcomeRegistry:
    """Resolve one primary outcome from the latest verified immutable revision."""

    revision: OutcomeRegistryRevision = outcomes.get(owner_id, registry_id)
    definition = next(
        (item for item in revision.outcomes if item.outcome_id == primary_outcome_id),
        None,
    )
    if definition is None:
        raise StudyEligibilityError("primary outcome is absent from the selected registry")
    prespecified_primary_ids = {
        endpoint.outcome_id
        for analysis in revision.analyses
        for endpoint in analysis.endpoints
        if endpoint.purpose is EndpointPurpose.PRIMARY
    }
    if definition.outcome_id not in prespecified_primary_ids:
        raise StudyEligibilityError("selected outcome is not prespecified as primary")
    return FrozenOutcomeRegistry(
        registry_id=revision.registry_id,
        revision=revision.revision,
        registry_sha256=revision.registry_sha256,
        primary_outcome_id=definition.outcome_id,
        primary_outcome_label=definition.label,
        unit=definition.unit,
        direction=definition.direction.value,
    )


def current_veto_reasons(
    owner_id: str,
    protocol: StudyProtocol,
    programmes: ProgrammeStore,
    qualifications: QualificationRegistry,
) -> tuple[str, ...]:
    """Return every current programme or qualification veto, never fail open.

    A double-blind study names no programme; its arms are one audio preset, so only its stop
    rules and the events the account holder reports can stop it.
    """

    reasons: list[str] = []
    for label, frozen in (("A", protocol.programme_a), ("B", protocol.programme_b)):
        if frozen is None:
            continue
        try:
            version = programmes.get_version(
                owner_id,
                frozen.programme_id,
                frozen.version,
            )
            if version.lifecycle is not ProgrammeLifecycle.ACTIVE:
                reasons.append(f"Programme {label} is no longer active.")
            claim = qualifications.get_claim(owner_id, frozen.qualification_id)
            if claim.status is not QualificationStatus.QUALIFIED:
                reasons.append(f"Programme {label} is no longer qualified.")
        except (
            ProgrammeNotFoundError,
            ProgrammeConflictError,
            QualificationConflictError,
            QualificationNotFoundError,
            ValueError,
        ):
            reasons.append(f"Programme {label} eligibility is unavailable.")
    return tuple(reasons)
