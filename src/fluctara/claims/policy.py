# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Promotion Policy
"""Fail-closed origin, use, evidence, and reviewer policy for claims."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from fluctara.claims.contracts import (
    ClaimDisposition,
    ClaimEvidenceDisclosure,
    ClaimEvidenceStage,
    ClaimIntendedUse,
    ClaimLifecycleRevision,
    ClaimOrigin,
    ReviewerKind,
)

_EVIDENCE_REVIEW_STAGES = (
    ClaimEvidenceStage.SPECULATIVE,
    ClaimEvidenceStage.EXPLORATORY,
    ClaimEvidenceStage.MEASURED,
    ClaimEvidenceStage.ANALYSED,
    ClaimEvidenceStage.REPLICATED,
    ClaimEvidenceStage.PRODUCT_SUPPORTED,
)


class ClaimPolicyViolation(ValueError):
    """A requested claim state or transition is not authorised."""


def validate_initial_claim(
    origin: ClaimOrigin,
    intended_use: ClaimIntendedUse,
    stage: ClaimEvidenceStage,
) -> None:
    """Validate an initial origin, intended use, and evidence stage."""
    _reject_health_recommendation(intended_use)
    expected = {
        ClaimOrigin.CULTURAL_RECORD: (
            ClaimIntendedUse.CULTURAL_CONTEXT,
            ClaimEvidenceStage.CULTURAL,
        ),
        ClaimOrigin.EXPERIMENTAL_LAB: (
            ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
            ClaimEvidenceStage.EXPLORATORY,
        ),
    }
    if origin in expected and (intended_use, stage) != expected[origin]:
        raise ClaimPolicyViolation(
            "cultural and Experimental Lab origins have fixed uses and stages"
        )
    if origin is ClaimOrigin.EVIDENCE_REVIEW and stage is not ClaimEvidenceStage.SPECULATIVE:
        raise ClaimPolicyViolation("evidence-review claims begin as speculative")
    if origin is ClaimOrigin.EVIDENCE_REVIEW and intended_use in {
        ClaimIntendedUse.CULTURAL_CONTEXT,
        ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
    }:
        raise ClaimPolicyViolation("evidence-review claims require an evidence or product use")


def validate_promotion(
    current: ClaimLifecycleRevision,
    target: ClaimEvidenceStage,
    reviewer_kind: ReviewerKind,
    *,
    evidence_clear: bool,
    expires_at: datetime,
    now: datetime | None = None,
) -> None:
    """Validate one adjacent human-reviewed evidence promotion."""
    instant = now or datetime.now(UTC)
    if current.origin is not ClaimOrigin.EVIDENCE_REVIEW:
        raise ClaimPolicyViolation("cultural and Experimental Lab claims cannot be promoted")
    if current.disposition.value != "active" or current.expires_at <= instant:
        raise ClaimPolicyViolation("inactive or expired claims cannot be promoted")
    if reviewer_kind is not ReviewerKind.ACCOUNTABLE_HUMAN:
        raise ClaimPolicyViolation("only an accountable human may approve a promotion")
    if not evidence_clear:
        raise ClaimPolicyViolation("promotion evidence is missing, withdrawn, or contradictory")
    if expires_at <= instant:
        raise ClaimPolicyViolation("promotion expiry must be in the future")
    try:
        current_index = _EVIDENCE_REVIEW_STAGES.index(current.stage)
    except ValueError as exc:
        raise ClaimPolicyViolation("current evidence-review stage is invalid") from exc
    if current_index == len(_EVIDENCE_REVIEW_STAGES) - 1:
        raise ClaimPolicyViolation("product-supported claims cannot be promoted further")
    if target is not _EVIDENCE_REVIEW_STAGES[current_index + 1]:
        raise ClaimPolicyViolation("claim promotions must advance exactly one evidence stage")
    if target is ClaimEvidenceStage.PRODUCT_SUPPORTED and current.intended_use is not (
        ClaimIntendedUse.PRODUCT_CLAIM
    ):
        raise ClaimPolicyViolation("only a declared product claim can become product supported")


def corrected_stage(origin: ClaimOrigin, intended_use: ClaimIntendedUse) -> ClaimEvidenceStage:
    """Return the conservative stage assigned to corrected content."""
    _reject_health_recommendation(intended_use)
    if origin is ClaimOrigin.CULTURAL_RECORD:
        if intended_use is not ClaimIntendedUse.CULTURAL_CONTEXT:
            raise ClaimPolicyViolation("cultural corrections must remain cultural context")
        return ClaimEvidenceStage.CULTURAL
    if origin is ClaimOrigin.EXPERIMENTAL_LAB:
        if intended_use is not ClaimIntendedUse.EXPLORATORY_HYPOTHESIS:
            raise ClaimPolicyViolation("Experimental Lab corrections must remain hypotheses")
        return ClaimEvidenceStage.EXPLORATORY
    if intended_use in {
        ClaimIntendedUse.CULTURAL_CONTEXT,
        ClaimIntendedUse.EXPLORATORY_HYPOTHESIS,
    }:
        raise ClaimPolicyViolation("evidence-review corrections require an evidence or product use")
    return ClaimEvidenceStage.SPECULATIVE


def validate_build_eligibility(
    claim: ClaimLifecycleRevision,
    *,
    now: datetime | None = None,
) -> None:
    """Require the exact current active product-supported claim."""
    instant = now or datetime.now(UTC)
    if claim.origin is not ClaimOrigin.EVIDENCE_REVIEW:
        raise ClaimPolicyViolation("cultural and Experimental Lab records cannot authorize a build")
    if claim.intended_use is ClaimIntendedUse.HEALTH_RECOMMENDATION:
        raise ClaimPolicyViolation("health recommendations are outside current intended use")
    if claim.intended_use is not ClaimIntendedUse.PRODUCT_CLAIM:
        raise ClaimPolicyViolation("only declared product claims can authorize product copy")
    if claim.stage is not ClaimEvidenceStage.PRODUCT_SUPPORTED:
        raise ClaimPolicyViolation("product claims require product-supported evidence")
    if claim.disposition.value != "active" or claim.expires_at <= instant:
        raise ClaimPolicyViolation("revoked or expired claims cannot authorize a build")


class EvidenceClass(StrEnum):
    """Canonical seven-class epistemic vocabulary shared across backend and app surfaces."""

    ASTRONOMY = "astronomy"
    MATHEMATICS = "mathematics"
    ESTABLISHED_SCIENCE = "established_science"
    HISTORY = "history"
    CONTESTED_RESEARCH = "contested_research"
    CULTURAL_TRADITION = "cultural_tradition"
    ESOTERIC_TRADITION = "esoteric_tradition"


EVIDENCE_CLASSES: tuple[EvidenceClass, ...] = tuple(EvidenceClass)
"""Ordered tuple of all permitted epistemic classes (exact parity with the app union)."""

EVIDENCE_LABELS: Mapping[EvidenceClass, str] = MappingProxyType(
    {
        EvidenceClass.ASTRONOMY: "Astronomy",
        EvidenceClass.MATHEMATICS: "Mathematics",
        EvidenceClass.ESTABLISHED_SCIENCE: "Established science",
        EvidenceClass.HISTORY: "History",
        EvidenceClass.CONTESTED_RESEARCH: "Contested research",
        EvidenceClass.CULTURAL_TRADITION: "Cultural tradition",
        EvidenceClass.ESOTERIC_TRADITION: "Esoteric tradition",
    }
)
"""Canonical human-readable display labels shared with the web application."""

CLAIM_STAGE_TO_EVIDENCE_CLASS: Mapping[ClaimEvidenceStage, EvidenceClass] = MappingProxyType(
    {
        ClaimEvidenceStage.CULTURAL: EvidenceClass.CULTURAL_TRADITION,
        ClaimEvidenceStage.SPECULATIVE: EvidenceClass.CONTESTED_RESEARCH,
        ClaimEvidenceStage.EXPLORATORY: EvidenceClass.CONTESTED_RESEARCH,
        ClaimEvidenceStage.MEASURED: EvidenceClass.CONTESTED_RESEARCH,
        ClaimEvidenceStage.ANALYSED: EvidenceClass.CONTESTED_RESEARCH,
        ClaimEvidenceStage.REPLICATED: EvidenceClass.ESTABLISHED_SCIENCE,
        ClaimEvidenceStage.PRODUCT_SUPPORTED: EvidenceClass.ESTABLISHED_SCIENCE,
    }
)
"""Canonical mapping from every claim lifecycle stage onto the shared seven-class union."""


def evidence_class_for_claim(
    origin: ClaimOrigin,
    stage: ClaimEvidenceStage,
    *,
    esoteric: bool = False,
) -> EvidenceClass:
    """Resolve a claim lifecycle origin and stage to its canonical shared evidence class.

    Parameters
    ----------
    origin : ClaimOrigin
        Immutable origin class of the claim record.
    stage : ClaimEvidenceStage
        Current evidence maturity stage of the claim record.
    esoteric : bool
        When ``True`` for cultural-record claims, selects ``esoteric_tradition`` rather
        than ``cultural_tradition``.
        Defaults to ``False``.

    Returns
    -------
    EvidenceClass
        One of the seven canonical epistemic classes shared with the web application.

    Raises
    ------
    ClaimPolicyViolation
        If ``stage`` is not a known :class:`ClaimEvidenceStage` member.
    """
    if origin is ClaimOrigin.CULTURAL_RECORD or stage is ClaimEvidenceStage.CULTURAL:
        return EvidenceClass.ESOTERIC_TRADITION if esoteric else EvidenceClass.CULTURAL_TRADITION
    mapped = CLAIM_STAGE_TO_EVIDENCE_CLASS.get(stage)
    if mapped is None:
        raise ClaimPolicyViolation("unmapped claim evidence stage")
    return mapped


def disclosure_for_claim(
    claim: ClaimLifecycleRevision,
    *,
    now: datetime | None = None,
    evidence_clear: bool = True,
) -> ClaimEvidenceDisclosure:
    """Project one authenticated claim head onto its reviewed shared evidence disclosure.

    Parameters
    ----------
    claim : ClaimLifecycleRevision
        Verified current claim revision from :class:`ClaimLifecycleStore`.
    now : datetime | None
        Optional UTC reference instant for expiry checks.
        Defaults to ``None``.
    evidence_clear : bool
        Whether the evidence permits disclosure of the claim.

    Returns
    -------
    ClaimEvidenceDisclosure
        Reviewed epistemic disclosure bound to the claim revision, stage, and expiry.
    """
    checked_at = now if now is not None else datetime.now(UTC)
    expired = claim.expires_at <= checked_at
    ev_class = evidence_class_for_claim(claim.origin, claim.stage)
    return ClaimEvidenceDisclosure(
        claim_id=claim.claim_id,
        revision=claim.revision,
        origin=claim.origin,
        stage=claim.stage,
        disposition=claim.disposition,
        expired=expired,
        active_for_disclosure=(
            claim.disposition is ClaimDisposition.ACTIVE and not expired and evidence_clear
        ),
        evidence_class=ev_class.value,
        evidence_label=EVIDENCE_LABELS[ev_class],
        source=claim.source,
        evidence=claim.evidence,
        expires_at=claim.expires_at,
    )


def evidence_contract_table() -> dict[str, Any]:
    """Return the serialisable canonical seven-class evidence contract table.

    Returns
    -------
    dict[str, Any]
        Versioned contract naming all seven permitted classes and the complete
        ``ClaimEvidenceStage`` mapping.
    """
    return {
        "schema": "fluctara.evidence-contract.v1",
        "classes": [item.value for item in EVIDENCE_CLASSES],
        "labels": {item.value: EVIDENCE_LABELS[item] for item in EVIDENCE_CLASSES},
        "stage_mapping": {
            stage.value: ev.value for stage, ev in CLAIM_STAGE_TO_EVIDENCE_CLASS.items()
        },
    }


def _reject_health_recommendation(intended_use: ClaimIntendedUse) -> None:
    if intended_use is ClaimIntendedUse.HEALTH_RECOMMENDATION:
        raise ClaimPolicyViolation("health recommendations are outside current intended use")


__all__ = [
    "CLAIM_STAGE_TO_EVIDENCE_CLASS",
    "EVIDENCE_CLASSES",
    "EVIDENCE_LABELS",
    "ClaimPolicyViolation",
    "EvidenceClass",
    "corrected_stage",
    "disclosure_for_claim",
    "evidence_class_for_claim",
    "evidence_contract_table",
    "validate_build_eligibility",
    "validate_initial_claim",
    "validate_promotion",
]
