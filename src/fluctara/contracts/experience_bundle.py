# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable experience manifest and reference contracts
"""Bind a closed portable archive to exact projects, media and token-free references.

Signatures establish integrity under a separately trusted issuer, never a new
licence or current source access. Purchased media remain reference-only and are
not permitted archive members. Existing project and purchase readers are reused.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    TypeAdapter,
    field_validator,
    model_serializer,
    model_validator,
)

from fluctara.contracts.programme_passport import canonical_programme_build_json
from fluctara.contracts.purchase_access import ContractVersion, PurchaseAsset
from fluctara.contracts.qualification import DetachedSignature
from fluctara.contracts.studio_audiovisual import StudioAudiovisualSettings
from fluctara.contracts.studio_export import (
    ExportDepth,
    ExportMasteringObservation,
    ExportRendererIdentity,
    ExportSettings,
    Frames,
    OperationId,
    Stereo,
)
from fluctara.contracts.studio_project import CreateStudioProject, Digest
from fluctara.contracts.workspace_reference import Identifier, WorkspaceReference
from fluctara.size_limits import MAX_EXPERIENCE_BYTES

MAX_EXPERIENCE_METADATA_BYTES = 256 * 2**10
MAX_EXPERIENCE_MANIFEST_BYTES = 65_536
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:[Zz]|[+-]\d{2}:\d{2})"
)
BundleProjection = Literal["private", "teaching"]
BundleClaimClassification = Literal["exploratory", "cultural"]
BundleFilename = Literal[
    "project.json",
    "receipt.json",
    "rights.json",
    "README.txt",
    "audio.wav",
    "audio.flac",
    "audio.mp3",
    "master.nut",
    "upload.mp4",
    "preview.mp4",
    "poster.png",
]
METADATA_FILES: frozenset[BundleFilename] = frozenset(
    {"project.json", "receipt.json", "rights.json", "README.txt"}
)
AUDIOVISUAL_FILES: frozenset[BundleFilename] = frozenset(
    {"master.nut", "upload.mp4", "preview.mp4", "poster.png", "audio.wav"}
)


def _json_tuple(value: object) -> object:
    """Accept wire arrays without coercing individual reference or file values."""
    return tuple(value) if isinstance(value, list) else value


def _absolute_time(value: datetime) -> datetime:
    """Normalize an explicit timezone-aware timestamp without guessing its offset."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Experience timestamps require a UTC offset")
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise ValueError("Experience timestamp exceeds the UTC calendar range") from None


def _wire_time(value: object) -> object:
    """Parse only the strict JSON timestamp spelling inside converted wire arrays."""
    if isinstance(value, str):
        if _TIMESTAMP.fullmatch(value) is None:
            raise ValueError("Experience timestamp must spell a date, time and UTC offset")
        return TypeAdapter(datetime).validate_json(json.dumps(value), strict=True)
    return value


AbsoluteTime = Annotated[datetime, BeforeValidator(_wire_time)]


class ExperienceModel(BaseModel):
    """Closed strict base for portable file and reference records."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class ExperienceFile(ExperienceModel):
    """One fixed archive role and the complete expected stored byte identity."""

    file: BundleFilename
    byte_length: Annotated[int, Field(ge=1, le=256 * 2**20)]
    sha256: Digest

    @model_validator(mode="after")
    def metadata_bound(self) -> Self:
        """Keep project, receipt, rights and explanation files separately bounded."""
        if self.file in METADATA_FILES and self.byte_length > MAX_EXPERIENCE_METADATA_BYTES:
            raise ValueError("Experience metadata exceeds its byte bound")
        return self


class ExperienceWorkspaceReference(ExperienceModel):
    """Exact metadata-only source/project/render pointer; no referenced bytes or grant."""

    kind: Literal["workspace"] = "workspace"
    reference: WorkspaceReference


class ExperiencePurchaseSelection(ExperienceModel):
    """Select an existing private purchase asset without supplying access credentials."""

    kind: Literal["purchase"] = "purchase"
    purchase_id: Identifier
    asset_id: Identifier


class ExperiencePurchaseReference(ExperienceModel):
    """Private token-free purchase snapshot requiring fresh authority before import.

    ``expires_at`` is the original purchase-access window, not a subscription or
    the lifetime of a previously downloaded copy. No purchase-session token,
    email, order claim, download URL or paid bytes are carried here.
    """

    kind: Literal["purchase"] = "purchase"
    purchase_id: Identifier
    asset: PurchaseAsset
    media_licence_version: ContractVersion
    expires_at: AbsoluteTime

    @field_validator("asset", mode="before")
    @classmethod
    def strict_asset(cls, value: object) -> PurchaseAsset:
        """Reuse the purchase shape while refusing coercion inside the portable reader."""
        asset = PurchaseAsset.model_validate(value, strict=True)
        if asset.byte_length > 9_007_199_254_740_991:
            raise ValueError("Purchase byte length is not an exact browser integer")
        return asset

    _expiry = field_validator("expires_at")(_absolute_time)


ExperienceReference = Annotated[
    ExperienceWorkspaceReference | ExperiencePurchaseReference, Field(discriminator="kind")
]
ExperienceReferenceSelection = Annotated[
    ExperienceWorkspaceReference | ExperiencePurchaseSelection, Field(discriminator="kind")
]


class ExperienceRights(ExperienceModel):
    """Original synthesis provenance and separately controlled companion references.

    The source classification describes the bundled generated media. Companion
    sources are metadata only, were not mixed into that media, and convey no
    sublicence. Teaching excludes private reference identifiers entirely.
    """

    schema_version: Literal["fluctara.experience-rights.v1"] = "fluctara.experience-rights.v1"
    projection: BundleProjection
    source_class: Literal["original_synthesis"] = "original_synthesis"
    source_licence: Literal["no_external_source_material"] = "no_external_source_material"
    reference_use: Literal["metadata_only_no_execution_grant"] = "metadata_only_no_execution_grant"
    claim_classification: BundleClaimClassification | None = None
    references: Annotated[
        tuple[ExperienceReference, ...], BeforeValidator(_json_tuple), Field(max_length=32)
    ] = ()

    @model_serializer(mode="wrap")
    def _serialize_without_unset_claim(
        self, handler: SerializerFunctionWrapHandler
    ) -> dict[str, Any]:
        """Omit ``claim_classification`` when unset so v1 six-key archives remain canonical."""
        dumped: dict[str, Any] = handler(self)
        if self.claim_classification is None:
            dumped.pop("claim_classification", None)
        return dumped

    @model_validator(mode="after")
    def private_references(self) -> Self:
        """Refuse reference disclosure in teaching and duplicate exact attachments."""
        if self.projection == "teaching" and self.references:
            raise ValueError("Teaching bundles cannot disclose private reference attachments")
        identities = [canonical_programme_build_json(item) for item in self.references]
        if len(set(identities)) != len(identities):
            raise ValueError("Experience references must be unique")
        return self


class ExperienceReceipt(ExperienceModel):
    """Portable render observation with no account, operation or saved-project identity."""

    schema_version: Literal["fluctara.experience-receipt.v1"] = "fluctara.experience-receipt.v1"
    project_sha256: Digest
    canonical_pcm_sha256: Digest
    sample_rate_hz: Annotated[int, Field(ge=8000, le=192000)]
    frame_count: Frames
    channels: Stereo = 2
    master_bit_depth: ExportDepth
    settings: ExportSettings | StudioAudiovisualSettings
    renderer: ExportRendererIdentity
    codec: Literal[
        "pcm_16bit",
        "pcm_24bit",
        "pcm_32bit",
        "flac",
        "libmp3lame-320k",
        "ffv1-pcm+h264-aac-review-package",
    ]
    mastering: ExportMasteringObservation

    @model_validator(mode="after")
    def render_identity(self) -> Self:
        """Keep the renderer family and declared precision tied to actual settings."""
        audiovisual = isinstance(self.settings, StudioAudiovisualSettings)
        codec = (
            "ffv1-pcm+h264-aac-review-package"
            if audiovisual
            else f"pcm_{self.settings.bit_depth}bit"
            if self.settings.format == "wav"
            else "flac"
            if self.settings.format == "flac"
            else "libmp3lame-320k"
        )
        if (
            (self.renderer.renderer == "fluctara.studio-audiovisual-renderer.v1") != audiovisual
            or self.master_bit_depth != self.settings.bit_depth
            or self.codec != codec
        ):
            raise ValueError("Experience receipt renderer or precision differs from settings")
        if self.mastering.clipped_samples > self.frame_count * self.channels:
            raise ValueError("Experience clipping count exceeds its PCM sample count")
        return self


class ExperienceManifest(ExperienceModel):
    """Signed payload binding every permitted file to one portable project projection."""

    projection: BundleProjection
    issued_at: AbsoluteTime
    project_sha256: Digest
    files: Annotated[tuple[ExperienceFile, ...], BeforeValidator(_json_tuple), Field(max_length=9)]

    _issued = field_validator("issued_at")(_absolute_time)

    @model_validator(mode="after")
    def exact_file_set(self) -> Self:
        """Require complete ordered roles, one supported media set and a finite total."""
        names = tuple(item.file for item in self.files)
        if names != tuple(sorted(set(names))):
            raise ValueError("Experience files must be unique and ordered")
        media = set(names) - METADATA_FILES
        if not METADATA_FILES.issubset(names) or media not in (
            {"audio.wav"},
            {"audio.flac"},
            {"audio.mp3"},
            AUDIOVISUAL_FILES,
        ):
            raise ValueError("Experience file roles are incomplete or unsupported")
        if sum(item.byte_length for item in self.files) > MAX_EXPERIENCE_BYTES:
            raise ValueError("Experience files exceed the archive byte bound")
        return self


class SignedExperienceManifest(ExperienceModel):
    """Exact manifest text with integrity and a separately trustable Ed25519 signature.

    A valid embedded signature alone does not identify a trusted issuer. Readers
    must compare its key ID and public key with independently configured keys.
    """

    schema_version: Literal["fluctara.experience-bundle.v1"] = "fluctara.experience-bundle.v1"
    projection: BundleProjection
    content_json: Annotated[str, Field(min_length=1, max_length=MAX_EXPERIENCE_MANIFEST_BYTES)]
    sha256: Digest
    signature: DetachedSignature

    @model_validator(mode="after")
    def exact_manifest(self) -> Self:
        """Reject modified, noncanonical, oversized or inconsistently signed metadata."""
        encoded = self.content_json.encode("utf-8")
        if len(encoded) > MAX_EXPERIENCE_MANIFEST_BYTES:
            raise ValueError("Experience manifest exceeds its UTF-8 byte bound")
        if hashlib.sha256(encoded).hexdigest() != self.sha256:
            raise ValueError("Experience manifest digest differs")
        manifest = self.manifest()
        if canonical_programme_build_json(manifest) != self.content_json:
            raise ValueError("Experience manifest text is not canonical")
        if manifest.projection != self.projection or self.signature.signed_sha256 != self.sha256:
            raise ValueError("Experience manifest projection or signature binding differs")
        return self

    def manifest(self) -> ExperienceManifest:
        """Decode the supported strict manifest without conferring issuer or source trust."""
        return ExperienceManifest.model_validate_json(self.content_json)


class ExportExperienceBundle(ExperienceModel):
    """Deliberately export an owned completed job and optional reference-only attachments."""

    operation_id: OperationId
    projection: BundleProjection
    claim_classification: BundleClaimClassification | None = None
    references: Annotated[
        tuple[ExperienceReferenceSelection, ...], BeforeValidator(_json_tuple), Field(max_length=32)
    ] = ()


class CreateExperienceProject(CreateStudioProject):
    """Bind existing owner-scoped SQL replay to the whole imported bundle digest."""

    bundle_sha256: Digest


class ExperienceCapabilities(ExperienceModel):
    """Current operator-selected file admission and separately configured public pins."""

    schema_version: Literal["fluctara.experience-capabilities.v1"] = (
        "fluctara.experience-capabilities.v1"
    )
    trusted_keys: Annotated[dict[Identifier, str], Field(max_length=16)]
    export_enabled: bool
    import_enabled: bool
    maximum_bytes: Annotated[int, Field(ge=MAX_EXPERIENCE_BYTES, le=MAX_EXPERIENCE_BYTES)] = (
        MAX_EXPERIENCE_BYTES
    )


class ExperienceReferencePage(ExperienceModel):
    """Bounded source and owned purchase choices without media or bearer values."""

    references: Annotated[
        tuple[ExperienceReference, ...], BeforeValidator(_json_tuple), Field(max_length=39)
    ]
    next_cursor: Annotated[str | None, Field(max_length=1024)] = None
