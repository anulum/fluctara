# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol Package Contracts
"""Versioned, content-addressed protocol package and compilation contracts.

Rust owns the interchange shape. These Python mirrors form the API/compiler
trust boundary. A package records a validated intervention-IR template and
permits only bounded scalar target substitutions. It does not qualify hardware,
establish efficacy, certify safety, or authorise physical output.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.actuation import InterventionIR
from fluctara.contracts.capability import CapabilityDescriptor
from fluctara.contracts.qualification import DetachedSignature, QualificationClaim

PROTOCOL_PACKAGE_SCHEMA_V0 = "fluctara.protocol-package.v0"
PROTOCOL_PACKAGE_SCHEMA_V1 = "fluctara.protocol-package.v1"
PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1 = "fluctara.protocol-compilation-request.v1"
PROTOCOL_COMPILATION_RESULT_SCHEMA_V1 = "fluctara.protocol-compilation-result.v1"

MAX_GOALS = 32
MAX_INPUTS = 128
MAX_MEASURES = 128
MAX_ADAPTATIONS = 256
MAX_ASSETS = 256
MAX_BINDINGS = 256
MAX_PROPOSALS = 256
MAX_CHANNELS = 256
MAX_SEGMENTS = 4_096

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
VersionString = Annotated[str, Field(min_length=1, max_length=128)]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable base for protocol package records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class EvidenceCeiling(StrEnum):
    """Strongest claim vocabulary a package may support."""

    EXPLORATORY = "exploratory"
    FEASIBILITY = "feasibility"
    WELLNESS_SUPPORT = "wellness_support"
    CLINICAL_RESEARCH = "clinical_research"


class ProposalSource(StrEnum):
    """Provenance of a bounded scalar proposal.

    ``PURCHASER`` records that a person configuring a paid build chose the
    value. It grants nothing the other sources do not: every proposal is
    checked against the package's declared bounds regardless of who made it.
    It exists so a compilation receipt says who asked, which a profile-derived
    or generated value must never be mistaken for.
    """

    PROFILE = "profile"
    CONTEXT = "context"
    OPERATOR = "operator"
    GENERATIVE = "generative"
    PURCHASER = "purchaser"


class ProtocolAsset(FrozenModel):
    """Content-addressed immutable package asset."""

    asset_id: Identifier
    media_type: Annotated[str, Field(min_length=1, max_length=255)]
    sha256: Digest
    size_bytes: Annotated[int, Field(ge=0, le=9_007_199_254_740_991)]


class AdaptationRule(FrozenModel):
    """Only mutable scalar target admitted by the deterministic compiler."""

    adaptation_id: Identifier
    channel_id: Identifier
    segment_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    minimum: FiniteNumber
    maximum: FiniteNumber

    @model_validator(mode="after")
    def ordered_bounds(self) -> Self:
        """Require finite adaptation bounds in ascending order."""

        if self.maximum < self.minimum:
            raise ValueError("adaptation maximum must be greater than or equal to minimum")
        return self


class FallbackPolicy(FrozenModel):
    """Fail-closed package behavior when compilation cannot proceed."""

    mode: Literal["reject"]
    reason_code: Identifier


class StopPolicy(FrozenModel):
    """Mandatory stop behavior inherited unchanged by every compilation."""

    stop_together: Literal[True]
    maximum_latency_ns: Annotated[int, Field(gt=0, le=9_007_199_254_740_991)]
    acknowledgement_required: Literal[True]
    on_acknowledgement_timeout: Literal["quarantine"]


class CapabilityBinding(FrozenModel):
    """Exact IR-channel to discovered-capability binding."""

    ir_channel_id: Identifier
    capability_channel_id: Identifier


class ProtocolCompatibility(FrozenModel):
    """Exact runtime and qualification compatibility requirements."""

    device_id: Identifier
    descriptor_revision: Annotated[int, Field(ge=1, le=9_007_199_254_740_991)]
    firmware_version: VersionString
    application_id: Identifier
    application_version: VersionString
    operating_system: Identifier
    operating_system_version: VersionString
    allow_limited_qualification: bool = False
    bindings: tuple[CapabilityBinding, ...] = Field(default=(), max_length=MAX_BINDINGS)

    @model_validator(mode="after")
    def unique_bindings(self) -> Self:
        """Reject ambiguous IR or capability channel bindings."""

        _require_unique(
            tuple(binding.ir_channel_id for binding in self.bindings),
            "binding ir_channel_id",
        )
        _require_unique(
            tuple(binding.capability_channel_id for binding in self.bindings),
            "binding capability_channel_id",
        )
        return self


class ProtocolCompilerConfig(FrozenModel):
    """Reproducible compiler identity and resource ceilings."""

    compiler_id: Identifier
    compiler_version: VersionString
    canonicalization: Literal["json-sorted-utf8"] = "json-sorted-utf8"
    max_channels: Annotated[int, Field(ge=1, le=MAX_CHANNELS)]
    max_segments: Annotated[int, Field(ge=1, le=MAX_SEGMENTS)]
    max_assets: Annotated[int, Field(ge=0, le=MAX_ASSETS)]
    max_proposals: Annotated[int, Field(ge=0, le=MAX_PROPOSALS)]


class _PackageBody(FrozenModel):
    package_id: Identifier
    version: VersionString
    goals: tuple[Identifier, ...] = Field(min_length=1, max_length=MAX_GOALS)
    input_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_INPUTS)
    measure_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_MEASURES)
    ir_template: InterventionIR
    allowed_adaptations: tuple[AdaptationRule, ...] = Field(
        default=(),
        max_length=MAX_ADAPTATIONS,
    )
    fallback: FallbackPolicy
    stop: StopPolicy
    assets: tuple[ProtocolAsset, ...] = Field(default=(), max_length=MAX_ASSETS)
    evidence_ceiling: EvidenceCeiling
    compatibility: ProtocolCompatibility
    compiler: ProtocolCompilerConfig

    @field_validator("goals", "input_ids", "measure_ids")
    @classmethod
    def unique_sorted_identifiers(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if tuple(sorted(set(values))) != values:
            raise ValueError("package identifier tuples must be unique and ascending")
        return values

    @model_validator(mode="after")
    def validate_package_body(self) -> Self:
        _require_unique(
            tuple(asset.asset_id for asset in self.assets),
            "asset_id",
        )
        _require_unique(
            tuple(rule.adaptation_id for rule in self.allowed_adaptations),
            "adaptation_id",
        )
        if len(self.assets) > self.compiler.max_assets:
            raise ValueError("package assets exceed compiler resource ceiling")
        if len(self.ir_template.channels) > self.compiler.max_channels:
            raise ValueError("IR channels exceed compiler resource ceiling")
        segment_count = sum(len(channel.segments) for channel in self.ir_template.channels)
        if segment_count > self.compiler.max_segments:
            raise ValueError("IR segments exceed compiler resource ceiling")
        channels = {channel.channel_id: channel for channel in self.ir_template.channels}
        live_ids = {
            channel.channel_id
            for channel in self.ir_template.channels
            if channel.delivery_mode.value == "live_output"
        }
        binding_ids = {binding.ir_channel_id for binding in self.compatibility.bindings}
        if binding_ids != live_ids:
            raise ValueError("compatibility bindings must cover every live IR channel exactly")
        for rule in self.allowed_adaptations:
            channel = channels.get(rule.channel_id)
            if channel is None:
                raise ValueError("adaptation references an unknown IR channel")
            segment = next(
                (item for item in channel.segments if item.segment_id == rule.segment_id),
                None,
            )
            if segment is None:
                raise ValueError("adaptation references an unknown IR segment")
            if (
                segment.quantity_id != rule.quantity_id
                or segment.target.unit_ucum != rule.unit_ucum
            ):
                raise ValueError("adaptation quantity/unit must match its IR segment")
            if not any(
                limit.quantity_id == rule.quantity_id
                and limit.unit_ucum == rule.unit_ucum
                and (limit.minimum is None or rule.minimum >= limit.minimum)
                and (limit.maximum is None or rule.maximum <= limit.maximum)
                for limit in channel.limits
            ):
                raise ValueError("adaptation bounds must remain inside one declared safety limit")
        return self


class LegacyProtocolPackageV0(_PackageBody):
    """Unsigned legacy package shape accepted only at the migration boundary."""

    schema_id: Literal["fluctara.protocol-package.v0"] = Field(
        default="fluctara.protocol-package.v0",
        alias="schema",
    )


class ProtocolPackageV1(_PackageBody):
    """Content-addressed v1 package with optional detached authentication."""

    schema_id: Literal["fluctara.protocol-package.v1"] = Field(
        default="fluctara.protocol-package.v1",
        alias="schema",
    )
    package_sha256: Digest
    signature: DetachedSignature | None = None

    @model_validator(mode="after")
    def verify_package_identity(self) -> Self:
        """Verify the package digest and any supplied detached signature."""

        expected = protocol_package_digest(self)
        if self.package_sha256 != expected:
            raise ValueError("package_sha256 does not authenticate the package body")
        if self.signature is not None and self.signature.signed_sha256 != expected:
            raise ValueError("package signature digest must match package_sha256")
        return self


class AdaptationProposal(FrozenModel):
    """One scalar proposal for a predeclared adaptation rule."""

    adaptation_id: Identifier
    value: FiniteNumber
    source: ProposalSource


class ProtocolCompilationRequest(FrozenModel):
    """Complete deterministic compiler input."""

    schema_id: Literal["fluctara.protocol-compilation-request.v1"] = Field(
        default="fluctara.protocol-compilation-request.v1",
        alias="schema",
    )
    package: ProtocolPackageV1
    profile_sha256: Digest
    context_sha256: Digest
    compile_at: datetime
    capability: CapabilityDescriptor
    qualification: QualificationClaim
    proposals: tuple[AdaptationProposal, ...] = Field(default=(), max_length=MAX_PROPOSALS)

    @field_validator("compile_at")
    @classmethod
    def aware_compile_time(cls, value: datetime) -> datetime:
        """Normalize an offset-aware compile timestamp to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("compile_at must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def unique_proposals(self) -> Self:
        """Reject duplicate proposals and enforce the package resource ceiling."""

        _require_unique(
            tuple(proposal.adaptation_id for proposal in self.proposals),
            "proposal adaptation_id",
        )
        if len(self.proposals) > self.package.compiler.max_proposals:
            raise ValueError("adaptation proposals exceed compiler resource ceiling")
        return self


class AppliedAdaptation(FrozenModel):
    """Auditable scalar change applied without changing package constraints."""

    adaptation_id: Identifier
    source: ProposalSource
    previous_value: FiniteNumber
    applied_value: FiniteNumber


class ProtocolCompilationResult(FrozenModel):
    """Deterministic compiled IR and its exact input/output digests."""

    schema_id: Literal["fluctara.protocol-compilation-result.v1"] = Field(
        default="fluctara.protocol-compilation-result.v1",
        alias="schema",
    )
    package_sha256: Digest
    inputs_sha256: Digest
    ir_sha256: Digest
    applied_adaptations: tuple[AppliedAdaptation, ...] = Field(
        default=(),
        max_length=MAX_PROPOSALS,
    )
    ir: InterventionIR


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def protocol_package_digest(package: ProtocolPackageV1 | LegacyProtocolPackageV0) -> str:
    """Return SHA-256 over the canonical package body, excluding auth wrappers."""

    body = package.model_dump(
        mode="json",
        by_alias=True,
        exclude={"schema_id", "package_sha256", "signature"},
    )
    return hashlib.sha256(_canonical_json(body).encode()).hexdigest()


def canonical_protocol_package_json(
    package: ProtocolPackageV1 | LegacyProtocolPackageV0,
) -> str:
    """Serialize one package with stable ordering and aliases."""

    return _canonical_json(package.model_dump(mode="json", by_alias=True))


def migrate_protocol_package_v0(package: LegacyProtocolPackageV0) -> ProtocolPackageV1:
    """Upgrade an unsigned v0 package into content-addressed v1."""

    body = package.model_dump(mode="json", by_alias=True, exclude={"schema_id"})
    digest = hashlib.sha256(_canonical_json(body).encode()).hexdigest()
    return ProtocolPackageV1.model_validate(
        {
            "schema": PROTOCOL_PACKAGE_SCHEMA_V1,
            **body,
            "package_sha256": digest,
            "signature": None,
        }
    )


def rollback_protocol_package_v1(package: ProtocolPackageV1) -> LegacyProtocolPackageV0:
    """Project v1 back to the unsigned v0 body without changing semantics."""

    return LegacyProtocolPackageV0.model_validate(
        {
            "schema": PROTOCOL_PACKAGE_SCHEMA_V0,
            **package.model_dump(
                mode="json",
                by_alias=True,
                exclude={"schema_id", "package_sha256", "signature"},
            ),
        }
    )


def _require_unique(values: tuple[str, ...], label: str) -> None:
    if len(values) != len(set(values)):
        raise ValueError(f"{label} values must be unique")


__all__ = [
    "PROTOCOL_COMPILATION_REQUEST_SCHEMA_V1",
    "PROTOCOL_COMPILATION_RESULT_SCHEMA_V1",
    "PROTOCOL_PACKAGE_SCHEMA_V0",
    "PROTOCOL_PACKAGE_SCHEMA_V1",
    "AdaptationProposal",
    "AdaptationRule",
    "AppliedAdaptation",
    "CapabilityBinding",
    "EvidenceCeiling",
    "FallbackPolicy",
    "LegacyProtocolPackageV0",
    "ProposalSource",
    "ProtocolAsset",
    "ProtocolCompilationRequest",
    "ProtocolCompilationResult",
    "ProtocolCompilerConfig",
    "ProtocolCompatibility",
    "ProtocolPackageV1",
    "StopPolicy",
    "canonical_protocol_package_json",
    "migrate_protocol_package_v0",
    "protocol_package_digest",
    "rollback_protocol_package_v1",
]
