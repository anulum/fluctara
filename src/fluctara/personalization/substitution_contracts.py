# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Accessibility Substitution Contracts
"""Content-addressed contracts for reviewed accessibility alternatives."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ACCESSIBILITY_SUBSTITUTION_ATLAS_V1: Literal["fluctara.accessibility-substitution-atlas.v1"] = (
    "fluctara.accessibility-substitution-atlas.v1"
)
ACCESSIBILITY_SUBSTITUTION_ATLAS_V2: Literal["fluctara.accessibility-substitution-atlas.v2"] = (
    "fluctara.accessibility-substitution-atlas.v2"
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class FrozenModel(BaseModel):
    """Reject unknown fields and keep atlas records immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ReviewState(StrEnum):
    """Moderation state admitted by the substitution knowledge boundary."""

    APPROVED = "approved"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"


class RecipeLifecycle(StrEnum):
    """Operational state of one immutable recipe version."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"


class AlternativePreference(StrEnum):
    """Minimised user choice that may request an alternative."""

    VISUAL = "visual"
    TACTILE = "tactile"
    TEXT = "text"
    AUDIO = "audio"
    BONE_CONDUCTION = "bone_conduction"
    MONAURAL = "monaural"
    GENTLE = "gentle"


class SensoryLoad(StrEnum):
    """Qualitative target load disclosed without pretending to be a dose."""

    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class EvidenceLabel(StrEnum):
    """Maximum evidence statement carried by a recipe."""

    ENGINEERING_CONTRACT_ONLY = "engineering_contract_only"
    DELIVERY_MEASURED = "delivery_measured"
    HUMAN_TOLERABILITY_OBSERVED = "human_tolerability_observed"


class RecipeReview(FrozenModel):
    """Time-bounded moderation decision for an atlas or recipe."""

    review_id: Identifier
    state: ReviewState
    reviewer_role: Literal[
        "repository_maintainer",
        "product_safety_reviewer",
        "accessibility_reviewer",
    ]
    reviewed_at: datetime
    expires_at: datetime
    scope: Literal["engineering_selection_not_clinical_equivalence"]

    @field_validator("reviewed_at", "expires_at")
    @classmethod
    def aware_review_time(cls, value: datetime) -> datetime:
        """Normalise an offset-aware review time to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("review times must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def ordered_review_window(self) -> Self:
        """Require a non-empty review validity window."""

        if self.expires_at <= self.reviewed_at:
            raise ValueError("review expiry must follow review time")
        return self


def _ordered(values: tuple[str, ...], name: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{name} must be unique and ascending")
    return values


class AccessibilitySubstitutionRecipe(FrozenModel):
    """One reviewed mapping to a separately qualified candidate modality."""

    recipe_id: Identifier
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    lifecycle: RecipeLifecycle
    requested_preference: AlternativePreference
    source_modality_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    target_modality_ids: tuple[Identifier, ...] = Field(default=(), max_length=32)
    required_target_tags: tuple[Identifier, ...] = Field(default=(), max_length=16)
    required_setup_ids: tuple[Identifier, ...] = Field(default=(), max_length=32)
    contraindication_refs: tuple[Identifier, ...] = Field(default=(), max_length=32)
    source_refs: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    safety_policy_sha256: Digest
    evidence_label: EvidenceLabel
    uncertainty: Literal["unquantified", "bounded_high", "bounded_moderate"]
    sensory_load: SensoryLoad
    goal_preservation: Literal["target_package_declared_goals_only"]
    outcome_equivalence: Literal[False] = False
    review: RecipeReview
    user_explanation: Annotated[str, Field(min_length=40, max_length=512)]

    @field_validator(
        "source_modality_ids",
        "target_modality_ids",
        "required_target_tags",
        "required_setup_ids",
        "contraindication_refs",
        "source_refs",
    )
    @classmethod
    def ordered_identifier_sets(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Keep all set-like recipe fields canonical for stable digests."""

        return _ordered(values, getattr(info, "field_name", "values"))

    @model_validator(mode="after")
    def usable_target_description(self) -> Self:
        """Require an actuating modality or a named non-stimulatory target."""

        if not self.target_modality_ids and not self.required_target_tags:
            raise ValueError("recipe must declare a target modality or target tag")
        if self.requested_preference is AlternativePreference.TEXT:
            if self.target_modality_ids or "non_stimulatory" not in self.required_target_tags:
                raise ValueError("text recipes must be explicitly non-stimulatory")
            if self.sensory_load is not SensoryLoad.NONE:
                raise ValueError("non-stimulatory text recipes must declare no sensory load")
        elif not self.target_modality_ids:
            raise ValueError("actuating alternatives must declare a target modality")
        return self


class AccessibilitySubstitutionAtlas(FrozenModel):
    """Immutable reviewed atlas snapshot used by deterministic compilation."""

    schema_id: Literal[
        "fluctara.accessibility-substitution-atlas.v1",
        "fluctara.accessibility-substitution-atlas.v2",
    ] = Field(
        default=ACCESSIBILITY_SUBSTITUTION_ATLAS_V1,
        alias="schema",
    )
    atlas_id: Identifier
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    review: RecipeReview
    recipes: tuple[AccessibilitySubstitutionRecipe, ...] = Field(
        min_length=1,
        max_length=256,
    )
    atlas_sha256: Digest

    @model_validator(mode="after")
    def validate_atlas_identity(self) -> Self:
        """Reject schema/version drift, duplicate recipes, and a mismatched content digest."""

        if self.schema_id == ACCESSIBILITY_SUBSTITUTION_ATLAS_V1 and self.version != 1:
            raise ValueError("v1 substitution atlas schema requires version 1")
        if self.schema_id == ACCESSIBILITY_SUBSTITUTION_ATLAS_V2 and self.version < 2:
            raise ValueError("v2 substitution atlas schema requires version >= 2")
        identities = tuple(recipe.recipe_id for recipe in self.recipes)
        _ordered(identities, "recipe identities")
        if self.atlas_sha256 != accessibility_substitution_atlas_digest(self):
            raise ValueError("atlas_sha256 does not authenticate the atlas body")
        return self


class SubstitutionDecision(FrozenModel):
    """Bounded explanation of one selected accessibility alternative."""

    recipe_id: Identifier
    recipe_version: Annotated[int, Field(ge=1)]
    atlas_id: Identifier
    atlas_version: Annotated[int, Field(ge=1)]
    source_modality_ids: tuple[Identifier, ...]
    target_modality_ids: tuple[Identifier, ...]
    requested_preference: AlternativePreference
    evidence_label: EvidenceLabel
    uncertainty: Literal["unquantified", "bounded_high", "bounded_moderate"]
    sensory_load: SensoryLoad
    required_setup_ids: tuple[Identifier, ...]
    source_refs: tuple[Identifier, ...]
    goal_preservation: Literal["target_package_declared_goals_only"]
    outcome_equivalence: Literal[False] = False
    user_explanation: str


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def accessibility_substitution_atlas_digest(atlas: AccessibilitySubstitutionAtlas) -> str:
    """Return SHA-256 over the canonical atlas body without its digest wrapper."""

    body = atlas.model_dump(
        mode="json",
        by_alias=True,
        exclude={"atlas_sha256"},
    )
    return hashlib.sha256(_canonical_json(body).encode()).hexdigest()


def canonical_accessibility_substitution_atlas_json(
    atlas: AccessibilitySubstitutionAtlas,
) -> str:
    """Serialise one atlas snapshot as stable UTF-8 JSON text."""

    return _canonical_json(atlas.model_dump(mode="json", by_alias=True))


__all__ = [
    "ACCESSIBILITY_SUBSTITUTION_ATLAS_V1",
    "ACCESSIBILITY_SUBSTITUTION_ATLAS_V2",
    "AccessibilitySubstitutionAtlas",
    "AccessibilitySubstitutionRecipe",
    "AlternativePreference",
    "EvidenceLabel",
    "RecipeLifecycle",
    "RecipeReview",
    "ReviewState",
    "SensoryLoad",
    "SubstitutionDecision",
    "accessibility_substitution_atlas_digest",
    "canonical_accessibility_substitution_atlas_json",
]
