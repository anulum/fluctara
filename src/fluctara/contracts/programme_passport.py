# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Passport Contracts
"""Content-addressed programme passports and completed build manifests."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.qualification import DetachedSignature, QualificationStatus

PROGRAMME_PASSPORT_SCHEMA_V1: Literal["fluctara.programme-passport.v1"] = (
    "fluctara.programme-passport.v1"
)
PROGRAMME_BUILD_MANIFEST_SCHEMA_V1: Literal["fluctara.programme-build-manifest.v1"] = (
    "fluctara.programme-build-manifest.v1"
)
PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1: Literal["fluctara.programme-passport-public.v1"] = (
    "fluctara.programme-passport-public.v1"
)
REPRODUCIBILITY_RECEIPT_SCHEMA_V1: Literal["fluctara.programme-reproducibility-receipt.v1"] = (
    "fluctara.programme-reproducibility-receipt.v1"
)
BUILD_STATE: Literal["candidate_not_published"] = "candidate_not_published"
BUILD_AUTHORITY: str = (
    "build evidence only; not publication, sale, calibrated platform delivery, "
    "hearing safety, visual safety, efficacy, certification, or regulatory approval"
)
PUBLIC_AUTHORITY: Literal[
    "public-safe build facts only; not publication, safety, efficacy, or certification"
] = "public-safe build facts only; not publication, safety, efficacy, or certification"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
PrefixedDigest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Version = Annotated[str, Field(min_length=1, max_length=128)]
SafeFilename = Annotated[str, Field(min_length=1, max_length=240)]

REQUIRED_BUILD_GATE_IDS = (
    "CHN-001",
    "CHN-002",
    "COD-001",
    "COD-002",
    "EVD-003",
    "LIC-001",
    "LIC-002",
    "MST-001",
    "MST-002",
    "MST-003",
    "PAS-001",
    "PAS-002",
    "PAS-003",
    "PAS-004",
    "SEC-001",
    "SEC-004",
)


class FrozenModel(BaseModel):
    """Closed immutable base for programme-build wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ProgrammeLifecycleSnapshot(StrEnum):
    """Lifecycle state copied from one exact catalogue version."""

    DRAFT = "draft"
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class ReproducibilityMode(StrEnum):
    """Truthful source regeneration classification."""

    DETERMINISTIC_REBUILD = "deterministic_rebuild"
    RETAINED_NONDETERMINISTIC_SOURCE = "retained_nondeterministic_source"


class ProgrammeAssetRole(StrEnum):
    """Role of one exact build asset."""

    SOURCE_MATERIAL = "source_material"
    COMMERCIAL_AUDIO = "commercial_audio"
    PREVIEW_AUDIO = "preview_audio"
    PREVIEW_VIDEO = "preview_video"
    EXPLANATORY_VISUALISATION = "explanatory_visualisation"
    CYMATICS_VIDEO = "cymatics_video"
    ARTWORK = "artwork"
    THUMBNAIL = "thumbnail"
    CAPTIONS = "captions"
    TRANSCRIPT = "transcript"
    DOCUMENT = "document"


class DeliveryClass(StrEnum):
    """Whether bytes are exact deliverables or platform-transcoded previews."""

    EXACT_DOWNLOAD = "exact_download"
    PLATFORM_TRANSCODED_PREVIEW = "platform_transcoded_preview"
    INTERNAL_EVIDENCE = "internal_evidence"


class VisualIntent(StrEnum):
    """Declared purpose of time-varying visual content."""

    NONE = "none"
    DECORATIVE_NON_RHYTHMIC = "decorative_non_rhythmic"
    EXPLANATORY_VISUALISATION = "explanatory_visualisation"
    CYMATICS_DEMONSTRATION = "cymatics_demonstration"
    RHYTHMIC_VISUAL_STIMULUS = "rhythmic_visual_stimulus"


class CymaticsSourceClass(StrEnum):
    """Provenance class for cymatics imagery."""

    MEASURED_PHYSICAL = "measured_physical"
    SIMULATED = "simulated"
    ARTISTIC_RENDER = "artistic_render"


class ClaimLifecycle(StrEnum):
    """Bounded evidence-claim lifecycle snapshot."""

    DRAFT = "draft"
    SUPPORTED = "supported"
    LIMITED = "limited"
    CONTRADICTED = "contradicted"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"
    CULTURAL = "cultural"
    SPECULATIVE = "speculative"
    EXPLORATORY = "exploratory"
    MEASURED = "measured"
    ANALYSED = "analysed"
    REPLICATED = "replicated"
    PRODUCT_SUPPORTED = "product_supported"


class ClaimIntendedUse(StrEnum):
    """Declared downstream use of one passport claim reference."""

    EVIDENCE_STATEMENT = "evidence_statement"
    PRODUCT_CLAIM = "product_claim"
    HEALTH_RECOMMENDATION = "health_recommendation"


class RightsStatus(StrEnum):
    """Commercial-use conclusion for one rights record."""

    CONCLUDED_COMMERCIAL_USE = "concluded_commercial_use"
    RESTRICTED = "restricted"
    EXPIRED = "expired"
    MISSING = "missing"


class BuildGateStatus(StrEnum):
    """Result of one release-policy gate at build time."""

    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    NOT_APPLICABLE_WITH_PROOF = "not_applicable_with_proof"


def _sorted_unique(values: tuple[str, ...], name: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{name} must be unique and ascending")
    return values


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must include a UTC offset")
    return value.astimezone(UTC)


def _safe_filename(value: str) -> str:
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError("filename must be a normalized safe relative POSIX path")
    return value


def _canonical(value: object) -> str:
    payload = (
        value.model_dump(mode="json", by_alias=True) if isinstance(value, BaseModel) else value
    )
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def _json_default(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, datetime):
        return _aware(value, "timestamp").isoformat().replace("+00:00", "Z")
    raise TypeError(f"unsupported canonical programme-build value: {type(value).__name__}")


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


class ProtocolBuildReference(FrozenModel):
    """Exact protocol package and compilation-result identity."""

    package_id: Identifier
    package_version: Version
    package_sha256: Digest
    compilation_inputs_sha256: Digest
    ir_sha256: Digest


class SeedRecord(FrozenModel):
    """Named deterministic seed without implied secrecy."""

    seed_id: Identifier
    algorithm: Identifier
    value: Annotated[int, Field(ge=0, le=2**63 - 1)]


class CalibrationAssumption(FrozenModel):
    """Hash-bound calibration assumption and its authority."""

    calibration_id: Identifier
    quantity_id: Identifier
    unit_ucum: Identifier
    authority: Identifier
    evidence_sha256: Digest


class SourceRecord(FrozenModel):
    """Immutable source custody mapped to one passport asset."""

    source_id: Identifier
    asset_id: Identifier
    source_class: Identifier
    provenance_sha256: Digest
    licence_evidence_sha256: Digest
    retained: bool


class BuildRecipe(FrozenModel):
    """Declarative build identity; it never contains an executable command."""

    builder_id: Identifier
    builder_version: Version
    repository_commit: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    repository_tree: Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
    dependency_lock_sha256: Digest
    environment_sha256: Digest
    configuration_sha256: Digest
    seeds: tuple[SeedRecord, ...] = Field(default=(), max_length=128)
    calibrations: tuple[CalibrationAssumption, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def deterministic_members(self) -> Self:
        """Require stable unique ordering for recipe members."""

        if tuple(sorted(self.seeds, key=lambda item: item.seed_id)) != self.seeds:
            raise ValueError("seeds must be unique and ascending by seed_id")
        if len({item.seed_id for item in self.seeds}) != len(self.seeds):
            raise ValueError("seed_id values must be unique")
        if (
            tuple(sorted(self.calibrations, key=lambda item: item.calibration_id))
            != self.calibrations
        ):
            raise ValueError("calibrations must be unique and ascending by calibration_id")
        if len({item.calibration_id for item in self.calibrations}) != len(self.calibrations):
            raise ValueError("calibration_id values must be unique")
        return self


class ClaimStateReference(FrozenModel):
    """Exact evidence-graph claim-state snapshot without status promotion."""

    claim_id: Identifier
    status: ClaimLifecycle
    evidence_graph_id: Identifier
    evidence_graph_revision: Annotated[int, Field(ge=1)]
    evidence_graph_sha256: Digest
    claim_object_sha256: Digest
    expires_at: datetime | None = None
    intended_use: ClaimIntendedUse = ClaimIntendedUse.EVIDENCE_STATEMENT
    claim_lifecycle_revision: Annotated[int, Field(ge=1)] | None = None
    claim_lifecycle_sha256: PrefixedDigest | None = None
    claim_lifecycle_mac: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime | None) -> datetime | None:
        """Normalize an optional claim expiry."""

        return None if value is None else _aware(value, "expires_at")

    @model_validator(mode="after")
    def validate_claim_authority(self) -> Self:
        """Require a complete lifecycle receipt for product-facing claims."""

        receipt = (
            self.claim_lifecycle_revision,
            self.claim_lifecycle_sha256,
            self.claim_lifecycle_mac,
        )
        if any(item is not None for item in receipt) != all(item is not None for item in receipt):
            raise ValueError("claim lifecycle receipt must be complete or absent")
        if self.intended_use is ClaimIntendedUse.HEALTH_RECOMMENDATION:
            raise ValueError("health recommendations are outside current intended use")
        if self.intended_use is ClaimIntendedUse.PRODUCT_CLAIM and (
            self.status is not ClaimLifecycle.PRODUCT_SUPPORTED or not all(receipt)
        ):
            raise ValueError("product claims require a product-supported lifecycle receipt")
        return self


class QualificationStateReference(FrozenModel):
    """Exact qualification-claim snapshot and retained limitations."""

    qualification_id: Identifier
    version: Annotated[int, Field(ge=1)]
    status: QualificationStatus
    claim_sha256: Digest
    expires_at: datetime | None = None
    limitations: tuple[str, ...] = Field(default=(), max_length=128)

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime | None) -> datetime | None:
        """Normalize an optional qualification expiry."""

        return None if value is None else _aware(value, "expires_at")

    @field_validator("limitations")
    @classmethod
    def ordered_limitations(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require deterministic non-empty limitation text."""

        cleaned = tuple(value.strip() for value in values)
        if any(not value or len(value) > 512 for value in cleaned):
            raise ValueError("limitations must contain 1 to 512 characters")
        return _sorted_unique(cleaned, "limitations")


class RightsReference(FrozenModel):
    """Exact rights evidence and bounded customer-use conclusion."""

    rights_id: Identifier
    status: RightsStatus
    evidence_sha256: Digest
    territories: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    customer_use_policy_sha256: Digest
    expires_at: datetime | None = None

    @field_validator("territories")
    @classmethod
    def ordered_territories(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require deterministic territory ordering."""

        return _sorted_unique(values, "territories")

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime | None) -> datetime | None:
        """Normalize an optional rights expiry."""

        return None if value is None else _aware(value, "expires_at")


class SafetyEvidenceReference(FrozenModel):
    """Exact safety or release-policy evidence artifact."""

    policy_id: Identifier
    policy_version: Version
    evidence_sha256: Digest
    rule_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=256)

    @field_validator("rule_ids")
    @classmethod
    def ordered_rules(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require deterministic rule ordering."""

        return _sorted_unique(values, "rule_ids")


_AUDIO_ROLES = frozenset(
    {
        ProgrammeAssetRole.COMMERCIAL_AUDIO,
        ProgrammeAssetRole.PREVIEW_AUDIO,
    }
)
_VIDEO_ROLES = frozenset(
    {
        ProgrammeAssetRole.PREVIEW_VIDEO,
        ProgrammeAssetRole.EXPLANATORY_VISUALISATION,
        ProgrammeAssetRole.CYMATICS_VIDEO,
    }
)


class ProgrammeBuildAsset(FrozenModel):
    """One expected source, deliverable or presentation artifact."""

    asset_id: Identifier
    role: ProgrammeAssetRole
    filename: SafeFilename
    media_type: Annotated[str, Field(min_length=3, max_length=128)]
    artifact_sha256: Digest
    byte_length: Annotated[int, Field(ge=1, le=17_592_186_044_416)]
    delivery_class: DeliveryClass
    source_asset_ids: tuple[Identifier, ...] = Field(default=(), max_length=128)
    rights_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=128)
    codec: Identifier | None = None
    container: Identifier | None = None
    sample_rate_hz: Annotated[int, Field(ge=1, le=768_000)] | None = None
    bit_depth: Annotated[int, Field(ge=1, le=64)] | None = None
    frame_count: Annotated[int, Field(ge=1)] | None = None
    duration_ns: Annotated[int, Field(ge=1)] | None = None
    channel_order: tuple[Identifier, ...] = Field(default=(), max_length=64)
    pixel_width: Annotated[int, Field(ge=1, le=32_768)] | None = None
    pixel_height: Annotated[int, Field(ge=1, le=32_768)] | None = None
    frame_rate_numerator: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    frame_rate_denominator: Annotated[int, Field(ge=1, le=1_000_000)] | None = None
    publication_targets: tuple[Identifier, ...] = Field(default=(), max_length=32)
    visual_intent: VisualIntent = VisualIntent.NONE
    visual_dose_receipt_sha256: Digest | None = None
    static_alternative_asset_id: Identifier | None = None
    cymatics_source_class: CymaticsSourceClass | None = None
    spoken_content: bool = False
    caption_asset_id: Identifier | None = None
    transcript_asset_id: Identifier | None = None
    release_id: Identifier | None = None

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        """Reject absolute, ambiguous and traversing artifact paths."""

        return _safe_filename(value)

    @field_validator("source_asset_ids", "rights_ids", "publication_targets", "channel_order")
    @classmethod
    def ordered_sets(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Require stable unique ordering where order has no media semantics."""

        name = getattr(info, "field_name", "values")
        if name == "channel_order":
            if len(values) != len(set(values)):
                raise ValueError("channel_order values must be unique")
            return values
        return _sorted_unique(values, name)

    @model_validator(mode="after")
    def media_semantics(self) -> Self:
        """Enforce audio, video, YouTube, cymatics and photosafety boundaries."""

        if self.role in _AUDIO_ROLES:
            if None in (
                self.codec,
                self.container,
                self.sample_rate_hz,
                self.frame_count,
                self.duration_ns,
            ):
                raise ValueError(
                    "audio assets require codec/container/rate/frame/duration metadata"
                )
            if not self.channel_order:
                raise ValueError("audio assets require explicit channel_order")
        if self.role in _VIDEO_ROLES:
            required = (
                self.codec,
                self.container,
                self.duration_ns,
                self.pixel_width,
                self.pixel_height,
                self.frame_rate_numerator,
                self.frame_rate_denominator,
            )
            if None in required:
                raise ValueError("video assets require codec/container/duration/frame geometry")
            if self.visual_intent is VisualIntent.NONE:
                raise ValueError("video assets require an explicit visual_intent")
        elif self.visual_intent is not VisualIntent.NONE:
            raise ValueError("visual_intent is only valid for video assets")
        if "youtube" in self.publication_targets and (
            self.role not in _VIDEO_ROLES
            or self.delivery_class is not DeliveryClass.PLATFORM_TRANSCODED_PREVIEW
        ):
            raise ValueError("YouTube targets require platform-transcoded video previews")
        if self.role is ProgrammeAssetRole.COMMERCIAL_AUDIO:
            if self.release_id is None or self.delivery_class is not DeliveryClass.EXACT_DOWNLOAD:
                raise ValueError("commercial audio requires an exact-download release_id")
        elif self.release_id is not None:
            raise ValueError("release_id is reserved for commercial audio")
        if self.visual_intent is VisualIntent.RHYTHMIC_VISUAL_STIMULUS:
            if self.visual_dose_receipt_sha256 is None or self.static_alternative_asset_id is None:
                raise ValueError(
                    "rhythmic visual stimulus requires dose evidence and static alternative"
                )
        elif self.visual_dose_receipt_sha256 is not None:
            raise ValueError("visual dose evidence is reserved for rhythmic visual stimulus")
        if self.role is ProgrammeAssetRole.CYMATICS_VIDEO:
            if (
                self.visual_intent is not VisualIntent.CYMATICS_DEMONSTRATION
                or self.cymatics_source_class is None
            ):
                raise ValueError("cymatics video requires source class and cymatics intent")
        elif self.cymatics_source_class is not None:
            raise ValueError("cymatics_source_class is reserved for cymatics video")
        if self.spoken_content and (
            self.caption_asset_id is None or self.transcript_asset_id is None
        ):
            raise ValueError("spoken audiovisual content requires captions and transcript")
        if not self.spoken_content and (
            self.caption_asset_id is not None or self.transcript_asset_id is not None
        ):
            raise ValueError("caption/transcript links require spoken_content")
        return self


class ProgrammePassportV1(FrozenModel):
    """Immutable semantic identity of one exact programme build recipe."""

    schema_id: Literal["fluctara.programme-passport.v1"] = Field(
        default=PROGRAMME_PASSPORT_SCHEMA_V1,
        alias="schema",
    )
    passport_id: Identifier
    programme_id: Identifier
    programme_version: Version
    catalogue_content_sha256: Digest
    lifecycle: ProgrammeLifecycleSnapshot
    supersedes_passport_sha256: Digest | None = None
    reproducibility_mode: ReproducibilityMode
    nondeterminism_reason: Identifier | None = None
    protocol: ProtocolBuildReference
    recipe: BuildRecipe
    sources: tuple[SourceRecord, ...] = Field(min_length=1, max_length=512)
    mastering_plan_sha256: Digest
    quality_profile_sha256: Digest
    release_policy_sha256: Digest
    assets: tuple[ProgrammeBuildAsset, ...] = Field(min_length=1, max_length=1024)
    claim_states: tuple[ClaimStateReference, ...] = Field(min_length=1, max_length=256)
    qualifications: tuple[QualificationStateReference, ...] = Field(
        min_length=1,
        max_length=256,
    )
    rights: tuple[RightsReference, ...] = Field(min_length=1, max_length=256)
    safety_evidence: tuple[SafetyEvidenceReference, ...] = Field(min_length=1, max_length=256)
    accessibility_statement_sha256: Digest
    support_policy_sha256: Digest
    rollback_policy_sha256: Digest
    limitations: tuple[str, ...] = Field(default=(), max_length=128)
    passport_sha256: Digest
    signature: DetachedSignature | None = None

    @field_validator("limitations")
    @classmethod
    def ordered_limitations(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require deterministic bounded limitation text."""

        cleaned = tuple(value.strip() for value in values)
        if any(not value or len(value) > 512 for value in cleaned):
            raise ValueError("limitations must contain 1 to 512 characters")
        return _sorted_unique(cleaned, "limitations")

    @model_validator(mode="after")
    def verify_passport(self) -> Self:
        """Verify digest, source mode and every internal asset reference."""

        if self.lifecycle is ProgrammeLifecycleSnapshot.SUPERSEDED:
            if self.supersedes_passport_sha256 is None:
                raise ValueError("superseded passport requires exact predecessor linkage")
        elif self.supersedes_passport_sha256 is not None:
            raise ValueError("supersedes_passport_sha256 requires superseded lifecycle")
        if self.reproducibility_mode is ReproducibilityMode.DETERMINISTIC_REBUILD:
            if self.nondeterminism_reason is not None:
                raise ValueError("deterministic builds cannot declare nondeterminism")
        elif self.nondeterminism_reason is None or not any(item.retained for item in self.sources):
            raise ValueError("non-deterministic sources require a reason and retained bytes")
        collections = {
            "asset_id": tuple(item.asset_id for item in self.assets),
            "filename": tuple(item.filename for item in self.assets),
            "source_id": tuple(item.source_id for item in self.sources),
            "claim_id": tuple(item.claim_id for item in self.claim_states),
            "qualification_id": tuple(item.qualification_id for item in self.qualifications),
            "rights_id": tuple(item.rights_id for item in self.rights),
        }
        for name, values in collections.items():
            if len(values) != len(set(values)):
                raise ValueError(f"{name} values must be unique")
        if tuple(sorted(self.assets, key=lambda item: item.asset_id)) != self.assets:
            raise ValueError("assets must be ascending by asset_id")
        asset_by_id = {item.asset_id: item for item in self.assets}
        rights_ids = {item.rights_id for item in self.rights}
        for source in self.sources:
            if source.asset_id not in asset_by_id:
                raise ValueError("source record must resolve to a passport asset")
        for asset in self.assets:
            if any(source_id not in asset_by_id for source_id in asset.source_asset_ids):
                raise ValueError("asset source lineage must resolve")
            if any(rights_id not in rights_ids for rights_id in asset.rights_ids):
                raise ValueError("asset rights references must resolve")
            for linked_id, role in (
                (asset.static_alternative_asset_id, ProgrammeAssetRole.ARTWORK),
                (asset.caption_asset_id, ProgrammeAssetRole.CAPTIONS),
                (asset.transcript_asset_id, ProgrammeAssetRole.TRANSCRIPT),
            ):
                if linked_id is not None and (
                    linked_id not in asset_by_id or asset_by_id[linked_id].role is not role
                ):
                    raise ValueError("audiovisual accessibility link has the wrong asset role")
        commercial_rights = {
            item.rights_id
            for item in self.rights
            if item.status is RightsStatus.CONCLUDED_COMMERCIAL_USE
        }
        for asset in self.assets:
            if asset.role is ProgrammeAssetRole.COMMERCIAL_AUDIO and not (
                set(asset.rights_ids) & commercial_rights
            ):
                raise ValueError("commercial audio requires concluded commercial-use rights")
        expected = programme_passport_digest(self)
        if self.passport_sha256 != expected:
            raise ValueError("passport_sha256 does not authenticate the passport body")
        if self.signature is not None and self.signature.signed_sha256 != expected:
            raise ValueError("passport signature must bind passport_sha256")
        return self


class BuildOutput(FrozenModel):
    """Observed bytes for one expected passport asset."""

    asset_id: Identifier
    filename: SafeFilename
    artifact_sha256: Digest
    byte_length: Annotated[int, Field(ge=1)]

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        """Reject unsafe output paths."""

        return _safe_filename(value)


class ReproducibilityReceipt(FrozenModel):
    """Observed deterministic rebuild or retained-source custody evidence."""

    schema_id: Literal["fluctara.programme-reproducibility-receipt.v1"] = Field(
        default=REPRODUCIBILITY_RECEIPT_SCHEMA_V1,
        alias="schema",
    )
    mode: ReproducibilityMode
    primary_inventory_sha256: Digest
    confirmation_inventory_sha256: Digest | None = None
    retained_source_ids: tuple[Identifier, ...] = Field(default=(), max_length=512)
    receipt_sha256: Digest

    @field_validator("retained_source_ids")
    @classmethod
    def ordered_sources(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require deterministic retained-source ordering."""

        return _sorted_unique(values, "retained_source_ids")

    @model_validator(mode="after")
    def verify_receipt(self) -> Self:
        """Verify mode semantics and the receipt digest."""

        if self.mode is ReproducibilityMode.DETERMINISTIC_REBUILD:
            if (
                self.confirmation_inventory_sha256 is None
                or self.confirmation_inventory_sha256 != self.primary_inventory_sha256
                or self.retained_source_ids
            ):
                raise ValueError("deterministic receipt requires identical dual inventories")
        elif self.confirmation_inventory_sha256 is not None or not self.retained_source_ids:
            raise ValueError("retained-source receipt requires source IDs and no confirmation")
        if self.receipt_sha256 != reproducibility_receipt_digest(self):
            raise ValueError("reproducibility receipt digest mismatch")
        return self


class ReleaseEvidenceReference(FrozenModel):
    """Verified commercial-audio release receipt stored with the build."""

    asset_id: Identifier
    release_id: Identifier
    passport_sha256: Digest
    receipt_filename: SafeFilename
    release_receipt_sha256: Digest

    @field_validator("receipt_filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        """Reject unsafe release-evidence paths."""

        return _safe_filename(value)


class BuildGateResult(FrozenModel):
    """Hash-bound result of one programme release-policy gate."""

    gate_id: Identifier
    status: BuildGateStatus
    evidence_sha256: Digest | None = None
    reason_code: Identifier | None = None

    @model_validator(mode="after")
    def proof_matches_status(self) -> Self:
        """Require proof for pass/N-A and a reason for non-passing results."""

        if self.status in {BuildGateStatus.PASS, BuildGateStatus.NOT_APPLICABLE_WITH_PROOF}:
            if self.evidence_sha256 is None or self.reason_code is not None:
                raise ValueError("passing and not-applicable gates require evidence only")
        elif self.reason_code is None:
            raise ValueError("failed or blocked gates require a reason_code")
        return self


class PublicProgrammeAsset(FrozenModel):
    """Public-safe exact asset facts and platform delivery limitation."""

    asset_id: Identifier
    role: ProgrammeAssetRole
    filename: SafeFilename
    media_type: str
    artifact_sha256: Digest
    byte_length: Annotated[int, Field(ge=1)]
    delivery_class: DeliveryClass
    codec: Identifier | None = None
    container: Identifier | None = None
    duration_ns: Annotated[int, Field(ge=1)] | None = None
    channel_order: tuple[Identifier, ...] = ()
    publication_targets: tuple[Identifier, ...] = ()
    visual_intent: VisualIntent = VisualIntent.NONE
    cymatics_source_class: CymaticsSourceClass | None = None
    platform_boundary: Literal[
        "exact_bytes_or_platform_transcoded_preview_not_calibrated_delivery"
    ] = "exact_bytes_or_platform_transcoded_preview_not_calibrated_delivery"


class PublicClaimState(FrozenModel):
    """Public-safe claim identity, status and expiry."""

    claim_id: Identifier
    status: ClaimLifecycle
    expires_at: datetime | None = None
    intended_use: ClaimIntendedUse


class PublicQualificationState(FrozenModel):
    """Public-safe qualification identity, status and limitations."""

    qualification_id: Identifier
    version: Annotated[int, Field(ge=1)]
    status: QualificationStatus
    expires_at: datetime | None = None
    limitations: tuple[str, ...] = ()


class ProgrammePassportPublicV1(FrozenModel):
    """Derived publication-safe projection; publication still needs approval."""

    schema_id: Literal["fluctara.programme-passport-public.v1"] = Field(
        default=PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1,
        alias="schema",
    )
    programme_id: Identifier
    programme_version: Version
    lifecycle: ProgrammeLifecycleSnapshot
    passport_sha256: Digest
    supersedes_passport_sha256: Digest | None = None
    assets: tuple[PublicProgrammeAsset, ...]
    claim_states: tuple[PublicClaimState, ...]
    qualifications: tuple[PublicQualificationState, ...]
    limitations: tuple[str, ...]
    authority: Literal[
        "public-safe build facts only; not publication, safety, efficacy, or certification"
    ] = PUBLIC_AUTHORITY
    public_projection_sha256: Digest

    @model_validator(mode="after")
    def verify_projection(self) -> Self:
        """Verify the projection digest."""

        if self.public_projection_sha256 != public_projection_digest(self):
            raise ValueError("public projection digest mismatch")
        return self


class ProgrammeBuildManifestV1(FrozenModel):
    """Completed build envelope binding passport, receipts and exact bytes."""

    schema_id: Literal["fluctara.programme-build-manifest.v1"] = Field(
        default=PROGRAMME_BUILD_MANIFEST_SCHEMA_V1,
        alias="schema",
    )
    build_id: Identifier
    build_state: Literal["candidate_not_published"] = BUILD_STATE
    built_at: datetime
    passport: ProgrammePassportV1
    outputs: tuple[BuildOutput, ...]
    reproducibility: ReproducibilityReceipt
    release_evidence: tuple[ReleaseEvidenceReference, ...]
    gate_results: tuple[BuildGateResult, ...]
    public_projection: ProgrammePassportPublicV1
    previous_build_manifest_sha256: Digest | None = None
    authority: str = BUILD_AUTHORITY
    build_manifest_sha256: Digest
    signature: DetachedSignature | None = None

    @field_validator("built_at")
    @classmethod
    def aware_built_at(cls, value: datetime) -> datetime:
        """Normalize the explicit build timestamp."""

        return _aware(value, "built_at")

    @model_validator(mode="after")
    def verify_manifest(self) -> Self:
        """Verify complete output, release, gate, projection and digest linkage."""

        passport_assets = {item.asset_id: item for item in self.passport.assets}
        if tuple(sorted(self.outputs, key=lambda item: item.asset_id)) != self.outputs:
            raise ValueError("outputs must be unique and ascending by asset_id")
        if len({item.asset_id for item in self.outputs}) != len(self.outputs):
            raise ValueError("output asset IDs must be unique")
        if set(passport_assets) != {item.asset_id for item in self.outputs}:
            raise ValueError("outputs must cover every passport asset exactly")
        for output in self.outputs:
            expected = passport_assets[output.asset_id]
            if (
                output.filename != expected.filename
                or output.artifact_sha256 != expected.artifact_sha256
                or output.byte_length != expected.byte_length
            ):
                raise ValueError("output metadata does not match passport asset")
        required_release_ids = {
            item.asset_id
            for item in self.passport.assets
            if item.role is ProgrammeAssetRole.COMMERCIAL_AUDIO
        }
        if len({item.asset_id for item in self.release_evidence}) != len(self.release_evidence):
            raise ValueError("release evidence asset IDs must be unique")
        if required_release_ids != {item.asset_id for item in self.release_evidence}:
            raise ValueError("commercial audio requires exactly one release receipt")
        for release in self.release_evidence:
            release_asset = passport_assets[release.asset_id]
            if (
                release.passport_sha256 != self.passport.passport_sha256
                or release.release_id != release_asset.release_id
            ):
                raise ValueError("release evidence does not bind passport and asset")
        gates = {item.gate_id: item for item in self.gate_results}
        if len(gates) != len(self.gate_results):
            raise ValueError("gate IDs must be unique")
        missing = set(REQUIRED_BUILD_GATE_IDS) - set(gates)
        failed = {
            gate_id
            for gate_id in REQUIRED_BUILD_GATE_IDS
            if gate_id in gates and gates[gate_id].status is not BuildGateStatus.PASS
        }
        if missing or failed:
            raise ValueError(
                f"required build gates must pass; missing={sorted(missing)} failed={sorted(failed)}"
            )
        if self.reproducibility.mode is not self.passport.reproducibility_mode:
            raise ValueError("reproducibility receipt mode does not match passport")
        if self.public_projection != project_public_passport(self.passport):
            raise ValueError("public projection must be derived from the passport")
        if self.authority != BUILD_AUTHORITY:
            raise ValueError("build authority boundary does not match v1")
        expected_digest = programme_build_manifest_digest(self)
        if self.build_manifest_sha256 != expected_digest:
            raise ValueError("build_manifest_sha256 does not authenticate the manifest")
        if self.signature is not None and self.signature.signed_sha256 != expected_digest:
            raise ValueError("manifest signature must bind build_manifest_sha256")
        return self


def programme_passport_digest(value: ProgrammePassportV1 | Mapping[str, Any]) -> str:
    """Return the canonical passport-body SHA-256 without auth wrappers."""

    payload = (
        value.model_dump(mode="json", by_alias=True)
        if isinstance(value, BaseModel)
        else dict(value)
    )
    for key in ("schema", "schema_id", "passport_sha256", "signature"):
        payload.pop(key, None)
    claim_states = payload.get("claim_states")
    if isinstance(claim_states, (list, tuple)):
        normalized_claims: list[dict[str, Any]] = []
        for item in claim_states:
            claim = (
                item.model_dump(mode="json")
                if isinstance(item, BaseModel)
                else dict(item)
            )
            claim.setdefault("intended_use", ClaimIntendedUse.EVIDENCE_STATEMENT.value)
            claim.setdefault("claim_lifecycle_revision", None)
            claim.setdefault("claim_lifecycle_sha256", None)
            claim.setdefault("claim_lifecycle_mac", None)
            normalized_claims.append(claim)
        payload["claim_states"] = normalized_claims
    return _digest(payload)


def reproducibility_receipt_digest(value: ReproducibilityReceipt | Mapping[str, Any]) -> str:
    """Return the canonical reproducibility-receipt body SHA-256."""

    payload = (
        value.model_dump(mode="json", by_alias=True)
        if isinstance(value, BaseModel)
        else dict(value)
    )
    for key in ("schema", "schema_id", "receipt_sha256"):
        payload.pop(key, None)
    return _digest(payload)


def public_projection_digest(value: ProgrammePassportPublicV1 | Mapping[str, Any]) -> str:
    """Return the canonical public-projection body SHA-256."""

    payload = (
        value.model_dump(mode="json", by_alias=True)
        if isinstance(value, BaseModel)
        else dict(value)
    )
    for key in ("schema", "schema_id", "public_projection_sha256"):
        payload.pop(key, None)
    return _digest(payload)


def programme_build_manifest_digest(value: ProgrammeBuildManifestV1 | Mapping[str, Any]) -> str:
    """Return the canonical completed-manifest SHA-256 without auth wrappers."""

    payload = (
        value.model_dump(mode="json", by_alias=True)
        if isinstance(value, BaseModel)
        else dict(value)
    )
    for key in ("schema", "schema_id", "build_manifest_sha256", "signature"):
        payload.pop(key, None)
    return _digest(payload)


def seal_programme_passport(body: Mapping[str, Any]) -> ProgrammePassportV1:
    """Validate and content-address an unsigned programme passport body."""

    payload = dict(body)
    payload.pop("passport_sha256", None)
    payload.setdefault("schema", PROGRAMME_PASSPORT_SCHEMA_V1)
    payload.setdefault("signature", None)
    payload["passport_sha256"] = programme_passport_digest(payload)
    return ProgrammePassportV1.model_validate(payload)


def seal_reproducibility_receipt(body: Mapping[str, Any]) -> ReproducibilityReceipt:
    """Validate and content-address one reproducibility observation."""

    payload = dict(body)
    payload.pop("receipt_sha256", None)
    payload.setdefault("schema", REPRODUCIBILITY_RECEIPT_SCHEMA_V1)
    payload["receipt_sha256"] = reproducibility_receipt_digest(payload)
    return ReproducibilityReceipt.model_validate(payload)


def project_public_passport(passport: ProgrammePassportV1) -> ProgrammePassportPublicV1:
    """Derive the minimal public-safe projection from a verified passport."""

    public_assets = tuple(
        PublicProgrammeAsset(
            asset_id=item.asset_id,
            role=item.role,
            filename=item.filename,
            media_type=item.media_type,
            artifact_sha256=item.artifact_sha256,
            byte_length=item.byte_length,
            delivery_class=item.delivery_class,
            codec=item.codec,
            container=item.container,
            duration_ns=item.duration_ns,
            channel_order=item.channel_order,
            publication_targets=item.publication_targets,
            visual_intent=item.visual_intent,
            cymatics_source_class=item.cymatics_source_class,
        )
        for item in passport.assets
        if item.delivery_class is not DeliveryClass.INTERNAL_EVIDENCE
    )
    body: dict[str, Any] = {
        "schema": PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1,
        "programme_id": passport.programme_id,
        "programme_version": passport.programme_version,
        "lifecycle": passport.lifecycle,
        "passport_sha256": passport.passport_sha256,
        "supersedes_passport_sha256": passport.supersedes_passport_sha256,
        "assets": public_assets,
        "claim_states": tuple(
            PublicClaimState(
                claim_id=item.claim_id,
                status=item.status,
                expires_at=item.expires_at,
                intended_use=item.intended_use,
            )
            for item in passport.claim_states
        ),
        "qualifications": tuple(
            PublicQualificationState(
                qualification_id=item.qualification_id,
                version=item.version,
                status=item.status,
                expires_at=item.expires_at,
                limitations=item.limitations,
            )
            for item in passport.qualifications
        ),
        "limitations": passport.limitations,
        "authority": PUBLIC_AUTHORITY,
    }
    body["public_projection_sha256"] = public_projection_digest(body)
    return ProgrammePassportPublicV1.model_validate(body)


def seal_programme_build_manifest(body: Mapping[str, Any]) -> ProgrammeBuildManifestV1:
    """Validate and content-address one completed unsigned build manifest."""

    payload = dict(body)
    payload.pop("build_manifest_sha256", None)
    payload.setdefault("schema", PROGRAMME_BUILD_MANIFEST_SCHEMA_V1)
    payload.setdefault("signature", None)
    payload.setdefault("build_state", BUILD_STATE)
    payload.setdefault("authority", BUILD_AUTHORITY)
    payload["build_manifest_sha256"] = programme_build_manifest_digest(payload)
    return ProgrammeBuildManifestV1.model_validate(payload)


def canonical_programme_build_json(value: BaseModel) -> str:
    """Serialize one verified programme-build contract deterministically."""

    return _canonical(value)


__all__ = [
    "BUILD_AUTHORITY",
    "BUILD_STATE",
    "PROGRAMME_BUILD_MANIFEST_SCHEMA_V1",
    "PROGRAMME_PASSPORT_PUBLIC_SCHEMA_V1",
    "PROGRAMME_PASSPORT_SCHEMA_V1",
    "REPRODUCIBILITY_RECEIPT_SCHEMA_V1",
    "REQUIRED_BUILD_GATE_IDS",
    "BuildGateResult",
    "BuildGateStatus",
    "BuildOutput",
    "BuildRecipe",
    "CalibrationAssumption",
    "ClaimLifecycle",
    "ClaimStateReference",
    "CymaticsSourceClass",
    "DeliveryClass",
    "ProgrammeAssetRole",
    "ProgrammeBuildAsset",
    "ProgrammeBuildManifestV1",
    "ProgrammeLifecycleSnapshot",
    "ProgrammePassportPublicV1",
    "ProgrammePassportV1",
    "ProtocolBuildReference",
    "PublicClaimState",
    "PublicProgrammeAsset",
    "PublicQualificationState",
    "QualificationStateReference",
    "ReleaseEvidenceReference",
    "ReproducibilityMode",
    "ReproducibilityReceipt",
    "RightsReference",
    "RightsStatus",
    "SafetyEvidenceReference",
    "SeedRecord",
    "SourceRecord",
    "VisualIntent",
    "canonical_programme_build_json",
    "programme_build_manifest_digest",
    "programme_passport_digest",
    "project_public_passport",
    "public_projection_digest",
    "reproducibility_receipt_digest",
    "seal_programme_build_manifest",
    "seal_programme_passport",
    "seal_reproducibility_receipt",
]
