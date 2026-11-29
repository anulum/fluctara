# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal Constraint Compiler Contracts
"""Closed contracts for deterministic, safety-subordinate personalization."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.context.contracts import ReadinessInputs
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.programme_catalogue import ProgrammeVersion
from fluctara.contracts.protocol_package import ProtocolCompilationResult, ProtocolPackageV1
from fluctara.contracts.qualification import QualificationClaim
from fluctara.profiles.contracts import SelectiveProfileResponse
from fluctara.utc_instants import utc_instant

from .substitution_contracts import AccessibilitySubstitutionAtlas, SubstitutionDecision

PERSONAL_CONSTRAINT_SCHEMA_V1: Literal["fluctara.personal-constraint-input.v1"] = (
    "fluctara.personal-constraint-input.v1"
)
PERSONAL_CONSTRAINT_RESULT_SCHEMA_V1: Literal["fluctara.personal-constraint-result.v1"] = (
    "fluctara.personal-constraint-result.v1"
)
PERSONAL_CONSTRAINT_EXPLANATION_V1: Literal["fluctara.personal-constraint-explanation.v1"] = (
    "fluctara.personal-constraint-explanation.v1"
)
CONSTRAINT_CANDIDATE_REGISTRY_V1: Literal["fluctara.constraint-candidate-registry.v1"] = (
    "fluctara.constraint-candidate-registry.v1"
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FiniteScalar = Annotated[float, Field(allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Reject unknown fields and keep compiler inputs immutable."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _sorted_unique(values: tuple[str, ...], field_name: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{field_name} must be unique and ascending")
    return values


class AdaptationPreference(FrozenModel):
    """Candidate-declared values for one already bounded package adaptation."""

    adaptation_id: Identifier
    conservative_value: FiniteScalar
    standard_value: FiniteScalar


class EnvironmentalBedOption(FrozenModel):
    """An optional package asset and its bounded mix control."""

    bed_id: Identifier
    asset_id: Identifier
    mix_adaptation_id: Identifier
    maximum_mix_level: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    explicit_request_required: Literal[True] = True


class EnvironmentalBedRequest(FrozenModel):
    """One explicit per-compilation comfort-background choice."""

    bed_id: Identifier
    mix_level: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class ConstraintCandidate(FrozenModel):
    """One deterministic programme-bound protocol-package option."""

    candidate_id: Identifier
    programme_id: Identifier
    programme_version: Identifier
    qualification_id: Identifier
    priority: Annotated[int, Field(ge=0, le=1_000_000)] = 100
    package: ProtocolPackageV1
    sensory_tags: tuple[Identifier, ...] = Field(default=(), max_length=64)
    substitution_for: tuple[Identifier, ...] = Field(default=(), max_length=32)
    substitution_recipe_ids: tuple[Identifier, ...] = Field(default=(), max_length=32)
    required_profile_field_ids: tuple[Identifier, ...] = Field(default=(), max_length=59)
    required_context_field_ids: tuple[Identifier, ...] = Field(default=(), max_length=16)
    allowed_activity: tuple[Identifier, ...] = Field(
        default=("resting",), min_length=1, max_length=4
    )
    allowed_environment_noise: tuple[Identifier, ...] = Field(
        default=("loud", "moderate", "quiet", "unknown"), min_length=1, max_length=4
    )
    allowed_environment_light: tuple[Identifier, ...] = Field(
        default=("bright", "comfortable", "dim", "unknown"), min_length=1, max_length=4
    )
    adaptation_preferences: tuple[AdaptationPreference, ...] = Field(default=(), max_length=256)
    environmental_beds: tuple[EnvironmentalBedOption, ...] = Field(default=(), max_length=32)

    @field_validator(
        "sensory_tags",
        "substitution_for",
        "substitution_recipe_ids",
        "required_profile_field_ids",
        "required_context_field_ids",
        "allowed_activity",
        "allowed_environment_noise",
        "allowed_environment_light",
    )
    @classmethod
    def ordered_identifier_sets(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Require stable sets so equivalent requests produce identical digests."""

        return _sorted_unique(values, getattr(info, "field_name", "values"))

    @model_validator(mode="after")
    def validate_candidate_metadata(self) -> Self:
        """Bind comfort controls to assets and adaptation rules in the package."""

        preference_ids = tuple(item.adaptation_id for item in self.adaptation_preferences)
        bed_ids = tuple(item.bed_id for item in self.environmental_beds)
        if tuple(sorted(set(preference_ids))) != preference_ids:
            raise ValueError("adaptation_preferences must be unique and ascending")
        if tuple(sorted(set(bed_ids))) != bed_ids:
            raise ValueError("environmental_beds must be unique and ascending")
        rules = {item.adaptation_id: item for item in self.package.allowed_adaptations}
        assets = {item.asset_id for item in self.package.assets}
        live_modalities = {
            channel.modality_id
            for channel in self.package.ir_template.channels
            if channel.delivery_mode.value == "live_output"
        }
        if live_modalities & set(self.substitution_for):
            raise ValueError("substitution_for cannot name a modality the candidate still emits")
        if bool(self.substitution_for) != bool(self.substitution_recipe_ids):
            raise ValueError(
                "substitution modalities and reviewed recipe identities must be supplied together"
            )
        for preference in self.adaptation_preferences:
            rule = rules.get(preference.adaptation_id)
            if rule is None:
                raise ValueError("adaptation preference is not declared by the package")
            if not (
                rule.minimum <= preference.conservative_value <= rule.maximum
                and rule.minimum <= preference.standard_value <= rule.maximum
            ):
                raise ValueError("adaptation preference exceeds the package envelope")
            if preference.conservative_value > preference.standard_value:
                raise ValueError(
                    "adaptation preference conservative_value must not exceed standard_value"
                )
        for bed in self.environmental_beds:
            if bed.asset_id not in assets:
                raise ValueError("environmental bed asset is not present in the package")
            rule = rules.get(bed.mix_adaptation_id)
            if (
                rule is None
                or rule.unit_ucum != "1"
                or not rule.minimum <= 0.0 <= rule.maximum
                or not rule.minimum <= bed.maximum_mix_level <= rule.maximum
            ):
                raise ValueError("environmental bed exceeds its package mix envelope")
            segment = next(
                (
                    segment
                    for channel in self.package.ir_template.channels
                    if channel.channel_id == rule.channel_id
                    for segment in channel.segments
                    if segment.segment_id == rule.segment_id
                ),
                None,
            )
            if segment is None or segment.target.value != 0.0:
                raise ValueError("environmental bed package template must default to off")
        return self


class PersonalConstraintInput(FrozenModel):
    """Complete deterministic input after authenticated owner-scoped lookup."""

    schema_id: Literal["fluctara.personal-constraint-input.v1"] = Field(
        default=PERSONAL_CONSTRAINT_SCHEMA_V1,
        alias="schema",
    )
    programme: ProgrammeVersion
    profile: SelectiveProfileResponse
    readiness: ReadinessInputs
    capability: CapabilityDescriptor
    qualifications: tuple[QualificationClaim, ...] = Field(min_length=1, max_length=128)
    substitution_atlas: AccessibilitySubstitutionAtlas
    compile_at: datetime
    candidates: tuple[ConstraintCandidate, ...] = Field(min_length=1, max_length=128)
    requested_environment_bed: EnvironmentalBedRequest | None = None

    @field_validator("compile_at")
    @classmethod
    def aware_compile_time(cls, value: datetime) -> datetime:
        """Make the safety instant explicit and canonical."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("compile_at must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def unique_inputs(self) -> Self:
        """Reject ambiguous candidates or duplicate projected field states."""

        candidate_ids = tuple(item.candidate_id for item in self.candidates)
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate_id values must be unique")
        profile_ids = tuple(item.field_id for item in self.profile.fields)
        context_ids = tuple(item.field_id for item in self.readiness.fields)
        qualification_ids = tuple(item.qualification_id for item in self.qualifications)
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("profile contains conflicting field states")
        if len(context_ids) != len(set(context_ids)):
            raise ValueError("context contains conflicting field states")
        if tuple(sorted(set(qualification_ids))) != qualification_ids:
            raise ValueError("qualifications must be unique and ascending by qualification_id")
        return self


class PersonalConstraintCommand(FrozenModel):
    """Authenticated API request containing identities, not decrypted personal data."""

    programme_id: Identifier
    programme_version: Identifier
    expected_profile_revision: Annotated[int, Field(ge=1)]
    context_revision: Annotated[int, Field(ge=1)]
    device_id: Identifier
    compile_at: datetime
    user_stop_active: bool = False
    contraindication_refs: tuple[Identifier, ...] = Field(default=(), max_length=32)
    candidates: tuple[ConstraintCandidate, ...] = Field(min_length=1, max_length=128)
    requested_environment_bed: EnvironmentalBedRequest | None = None

    @field_validator("compile_at")
    @classmethod
    def aware_compile_time(cls, value: datetime) -> datetime:
        """Require an offset-aware compilation instant and normalize it to UTC."""

        return utc_instant(value, "compile_at must include a UTC offset")

    @field_validator("contraindication_refs")
    @classmethod
    def unique_contraindications(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Return contraindication references in unique canonical order."""

        return _sorted_unique(values, "contraindication_refs")

    @model_validator(mode="after")
    def unique_candidates(self) -> Self:
        """Reject candidate sets containing ambiguous duplicate identifiers."""

        candidate_ids = tuple(item.candidate_id for item in self.candidates)
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate_id values must be unique")
        return self


class ConstraintCandidateRegistration(FrozenModel):
    """Operator-authored immutable candidate held outside browser custody."""

    schema_id: Literal["fluctara.constraint-candidate-registry.v1"] = Field(
        default=CONSTRAINT_CANDIDATE_REGISTRY_V1,
        alias="schema",
    )
    idempotency_key: Identifier
    display_name: Annotated[str, Field(min_length=1, max_length=160)]
    candidate: ConstraintCandidate
    playback_template_id: Identifier | None = None
    playback_asset_id: Identifier | None = None

    @model_validator(mode="after")
    def complete_playback_binding(self) -> Self:
        """Require template and package-asset identities together or neither."""

        if (self.playback_template_id is None) != (self.playback_asset_id is None):
            raise ValueError("playback_template_id and playback_asset_id must be supplied together")
        return self


class ConstraintCandidateSummary(FrozenModel):
    """Package-free candidate metadata safe for an authenticated cockpit."""

    candidate_id: Identifier
    display_name: str
    programme_id: Identifier
    programme_version: Identifier
    qualification_id: Identifier
    package_id: Identifier
    package_version: str
    package_sha256: Digest
    device_id: Identifier
    modality_ids: tuple[Identifier, ...]
    substitution_recipe_ids: tuple[Identifier, ...] = ()
    playback_template_id: Identifier | None = None
    playback_template_sha256: Digest | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def aware_created_time(cls, value: datetime) -> datetime:
        """Require an offset-aware registration time and normalize it to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must include a UTC offset")
        return value.astimezone(UTC)


class RegisteredPersonalConstraintCommand(FrozenModel):
    """Compile request containing registered candidate identities, never packages."""

    programme_id: Identifier
    programme_version: Identifier
    expected_profile_revision: Annotated[int, Field(ge=1)]
    context_revision: Annotated[int, Field(ge=1)]
    device_id: Identifier
    compile_at: datetime
    user_stop_active: bool = False
    contraindication_refs: tuple[Identifier, ...] = Field(default=(), max_length=32)
    candidate_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    requested_environment_bed: EnvironmentalBedRequest | None = None

    @field_validator("compile_at")
    @classmethod
    def aware_compile_time(cls, value: datetime) -> datetime:
        """Require an offset-aware compilation instant and normalize it to UTC."""

        return utc_instant(value, "compile_at must include a UTC offset")

    @field_validator("contraindication_refs", "candidate_ids")
    @classmethod
    def ordered_identity_sets(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Require deterministic unique identity sets in ascending order."""

        return _sorted_unique(values, getattr(info, "field_name", "values"))


class ExcludedOption(FrozenModel):
    """One candidate rejected before an IR could be selected."""

    candidate_id: Identifier
    reason_codes: tuple[Identifier, ...] = Field(min_length=1, max_length=32)


class ConstraintExplanation(FrozenModel):
    """Stable machine code plus bounded owner-facing explanation text."""

    code: Identifier
    source: Literal["profile", "context", "programme", "capability", "qualification", "user"]
    detail: str = Field(min_length=1, max_length=512)


class CompiledRoute(FrozenModel):
    """Selected qualified route without device marketing inference."""

    channel_id: Identifier
    modality_id: Identifier
    site_id: Identifier
    actuator_id: Identifier | None = None
    physical_channel_ids: tuple[Identifier, ...] = Field(default=(), max_length=64)


class ScalarEnvelope(FrozenModel):
    """Applied scalar and the package bounds that still govern it."""

    adaptation_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    minimum: FiniteScalar
    applied: FiniteScalar
    maximum: FiniteScalar


class EnvironmentalBedSelection(FrozenModel):
    """Explicitly selected comfort background and bounded applied mix."""

    bed_id: Identifier
    asset_id: Identifier
    mix_level: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]
    maximum_mix_level: Annotated[float, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class PersonalConstraintResult(FrozenModel):
    """Versioned decision record wrapping the existing compiled IR result."""

    schema_id: Literal["fluctara.personal-constraint-result.v1"] = Field(
        default=PERSONAL_CONSTRAINT_RESULT_SCHEMA_V1,
        alias="schema",
    )
    explanation_version: Literal["fluctara.personal-constraint-explanation.v1"] = (
        PERSONAL_CONSTRAINT_EXPLANATION_V1
    )
    selected_candidate_id: Identifier
    programme_id: Identifier
    programme_version: Identifier
    profile_revision: Annotated[int, Field(ge=1)]
    context_revision: Annotated[int, Field(ge=1)]
    capability_id: Identifier
    capability_revision: Annotated[int, Field(ge=1)]
    qualification_id: Identifier
    qualification_version: Annotated[int, Field(ge=1)]
    compile_at: datetime
    programme_sha256: Digest
    profile_sha256: Digest
    context_sha256: Digest
    constraint_sha256: Digest
    modalities: tuple[Identifier, ...]
    routes: tuple[CompiledRoute, ...]
    scalar_envelopes: tuple[ScalarEnvelope, ...]
    duration_ns: Annotated[int, Field(gt=0)]
    environmental_bed: EnvironmentalBedSelection | None = None
    substitutions: tuple[Identifier, ...] = ()
    substitution_decisions: tuple[SubstitutionDecision, ...] = ()
    calibration_requirements: tuple[Identifier, ...] = ()
    warnings: tuple[Identifier, ...] = ()
    excluded_options: tuple[ExcludedOption, ...] = ()
    explanation: tuple[ConstraintExplanation, ...]
    compilation: ProtocolCompilationResult

    @field_validator("compile_at")
    @classmethod
    def aware_result_time(cls, value: datetime) -> datetime:
        """Require an offset-aware result instant and normalize it to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("compile_at must include a UTC offset")
        return value.astimezone(UTC)
