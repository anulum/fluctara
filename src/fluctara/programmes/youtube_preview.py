# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Governed YouTube Preview Packages
"""Build self-verifying local upload packages without publishing them."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from fluctara.contracts.programme_passport import (
    CymaticsSourceClass,
    DeliveryClass,
    ProgrammeAssetRole,
    ProgrammeBuildAsset,
    ProgrammeBuildManifestV1,
    VisualIntent,
)
from fluctara.programmes.build import load_programme_candidate

YOUTUBE_PREVIEW_SCHEMA_V1: Literal["fluctara.youtube-preview-package.v1"] = (
    "fluctara.youtube-preview-package.v1"
)
YOUTUBE_PREVIEW_FILENAME = "youtube-preview-package.json"
YOUTUBE_PREVIEW_STATE: Literal["not_uploaded"] = "not_uploaded"
YOUTUBE_PLATFORM_BOUNDARY: Literal[
    "platform_transcoded_preview_not_exact_product_or_calibrated_delivery"
] = "platform_transcoded_preview_not_exact_product_or_calibrated_delivery"
YOUTUBE_PREVIEW_AUTHORITY: Literal[
    "local upload evidence only; not publication, safety, efficacy, sale, or release approval"
] = "local upload evidence only; not publication, safety, efficacy, sale, or release approval"

Identifier = Annotated[
    str,
    Field(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SafeFilename = Annotated[str, Field(min_length=1, max_length=1024)]
_VIDEO_ROLES = {
    ProgrammeAssetRole.PREVIEW_VIDEO,
    ProgrammeAssetRole.EXPLANATORY_VISUALISATION,
    ProgrammeAssetRole.CYMATICS_VIDEO,
}


class YouTubePreviewViolation(ValueError):
    """A local preview package or its source candidate failed closed."""


class _FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


def _safe_filename(value: str) -> str:
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise ValueError("filename must be a normalized safe relative POSIX path")
    return value


class YouTubePackageAsset(_FrozenModel):
    """One exact upload or accessibility file copied into a local package."""

    asset_id: Identifier
    role: ProgrammeAssetRole
    original_filename: SafeFilename
    package_filename: SafeFilename
    media_type: Annotated[str, Field(min_length=3, max_length=128)]
    artifact_sha256: Digest
    byte_length: Annotated[int, Field(ge=1)]
    delivery_class: DeliveryClass
    source_asset_ids: tuple[Identifier, ...] = ()
    publication_targets: tuple[Identifier, ...] = ()
    visual_intent: VisualIntent = VisualIntent.NONE
    cymatics_source_class: CymaticsSourceClass | None = None
    spoken_content: bool = False

    @field_validator("original_filename", "package_filename")
    @classmethod
    def safe_filenames(cls, value: str) -> str:
        """Reject ambiguous, absolute and traversing package paths."""

        return _safe_filename(value)


class YouTubeSourceReference(_FrozenModel):
    """Hash-only lineage reference; source bytes are not copied into the package."""

    asset_id: Identifier
    role: ProgrammeAssetRole
    filename: SafeFilename
    artifact_sha256: Digest
    byte_length: Annotated[int, Field(ge=1)]

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        """Reject unsafe lineage filenames."""

        return _safe_filename(value)


class YouTubePreviewPackageV1(_FrozenModel):
    """Content-addressed upload package derived from one verified build candidate."""

    schema_id: Literal["fluctara.youtube-preview-package.v1"] = Field(
        default=YOUTUBE_PREVIEW_SCHEMA_V1,
        alias="schema",
    )
    package_id: Identifier
    package_state: Literal["not_uploaded"] = YOUTUBE_PREVIEW_STATE
    source_build_id: Identifier
    source_build_manifest_sha256: Digest
    source_public_projection_sha256: Digest
    passport_sha256: Digest
    programme_id: Identifier
    programme_version: Annotated[str, Field(min_length=1, max_length=128)]
    upload_asset_id: Identifier
    caption_asset_id: Identifier | None = None
    transcript_asset_id: Identifier | None = None
    static_alternative_asset_id: Identifier | None = None
    visual_dose_receipt_sha256: Digest | None = None
    assets: tuple[YouTubePackageAsset, ...] = Field(min_length=1, max_length=4)
    source_lineage: tuple[YouTubeSourceReference, ...] = Field(default=(), max_length=128)
    limitations: tuple[Annotated[str, Field(min_length=1, max_length=512)], ...] = ()
    platform_boundary: Literal[
        "platform_transcoded_preview_not_exact_product_or_calibrated_delivery"
    ] = YOUTUBE_PLATFORM_BOUNDARY
    authority: Literal[
        "local upload evidence only; not publication, safety, efficacy, sale, or release approval"
    ] = YOUTUBE_PREVIEW_AUTHORITY
    package_sha256: Digest

    @field_validator("limitations")
    @classmethod
    def ordered_limitations(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Keep factual limitation text deterministic and duplicate-free."""

        if tuple(sorted(set(values))) != values:
            raise ValueError("limitations must be unique and ascending")
        return values

    @model_validator(mode="after")
    def verify_package(self) -> Self:
        """Validate upload identity, companions, lineage and the package digest."""

        if tuple(sorted(self.assets, key=lambda item: item.asset_id)) != self.assets:
            raise ValueError("package assets must be ascending by asset_id")
        if len({item.asset_id for item in self.assets}) != len(self.assets) or len(
            {item.package_filename for item in self.assets}
        ) != len(self.assets):
            raise ValueError("package asset IDs and filenames must be unique")
        by_id = {item.asset_id: item for item in self.assets}
        upload = by_id.get(self.upload_asset_id)
        if (
            upload is None
            or upload.role not in _VIDEO_ROLES
            or upload.delivery_class is not DeliveryClass.PLATFORM_TRANSCODED_PREVIEW
            or "youtube" not in upload.publication_targets
        ):
            raise ValueError("upload asset must be a YouTube platform-transcoded video")
        for linked_id, role in (
            (self.caption_asset_id, ProgrammeAssetRole.CAPTIONS),
            (self.transcript_asset_id, ProgrammeAssetRole.TRANSCRIPT),
            (self.static_alternative_asset_id, ProgrammeAssetRole.ARTWORK),
        ):
            if linked_id is not None and (
                linked_id not in by_id or by_id[linked_id].role is not role
            ):
                raise ValueError("linked accessibility asset has the wrong role")
        expected_asset_ids = {
            self.upload_asset_id,
            *(
                asset_id
                for asset_id in (
                    self.caption_asset_id,
                    self.transcript_asset_id,
                    self.static_alternative_asset_id,
                )
                if asset_id is not None
            ),
        }
        if set(by_id) != expected_asset_ids:
            raise ValueError("package must contain only the upload and its linked companions")
        if upload.spoken_content and (
            self.caption_asset_id is None or self.transcript_asset_id is None
        ):
            raise ValueError("spoken upload requires captions and transcript")
        if not upload.spoken_content and (
            self.caption_asset_id is not None or self.transcript_asset_id is not None
        ):
            raise ValueError("caption and transcript links require spoken content")
        if upload.visual_intent is VisualIntent.RHYTHMIC_VISUAL_STIMULUS and (
            self.visual_dose_receipt_sha256 is None or self.static_alternative_asset_id is None
        ):
            raise ValueError("rhythmic upload requires dose evidence and static alternative")
        if (
            upload.visual_intent is not VisualIntent.RHYTHMIC_VISUAL_STIMULUS
            and self.visual_dose_receipt_sha256 is not None
        ):
            raise ValueError("visual-dose evidence is reserved for rhythmic uploads")
        if (
            upload.role is ProgrammeAssetRole.CYMATICS_VIDEO
            and upload.cymatics_source_class is None
        ):
            raise ValueError("cymatics upload requires an explicit provenance class")
        if (
            upload.role is not ProgrammeAssetRole.CYMATICS_VIDEO
            and upload.cymatics_source_class is not None
        ):
            raise ValueError("cymatics provenance is reserved for cymatics uploads")
        if (
            tuple(sorted(self.source_lineage, key=lambda item: item.asset_id))
            != self.source_lineage
        ):
            raise ValueError("source lineage must be ascending by asset_id")
        if len({item.asset_id for item in self.source_lineage}) != len(self.source_lineage):
            raise ValueError("source lineage asset IDs must be unique")
        if set(upload.source_asset_ids) != {item.asset_id for item in self.source_lineage}:
            raise ValueError("source lineage must match the upload asset exactly")
        if self.package_sha256 != youtube_preview_package_digest(self):
            raise ValueError("package_sha256 does not authenticate the package")
        return self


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
    raise TypeError(f"unsupported preview-package value: {type(value).__name__}")


def youtube_preview_package_digest(
    value: YouTubePreviewPackageV1 | Mapping[str, Any],
) -> str:
    """Return the package-body SHA-256 without the schema or digest wrapper."""

    payload = (
        value.model_dump(mode="json", by_alias=True)
        if isinstance(value, BaseModel)
        else dict(value)
    )
    for key in ("schema", "schema_id", "package_sha256"):
        payload.pop(key, None)
    return hashlib.sha256(_canonical(payload).encode()).hexdigest()


def seal_youtube_preview_package(body: Mapping[str, Any]) -> YouTubePreviewPackageV1:
    """Validate and content-address one local not-uploaded package manifest."""

    payload = dict(body)
    payload.pop("package_sha256", None)
    payload.setdefault("schema", YOUTUBE_PREVIEW_SCHEMA_V1)
    payload.setdefault("package_state", YOUTUBE_PREVIEW_STATE)
    payload.setdefault("platform_boundary", YOUTUBE_PLATFORM_BOUNDARY)
    payload.setdefault("authority", YOUTUBE_PREVIEW_AUTHORITY)
    payload["assets"] = TypeAdapter(tuple[YouTubePackageAsset, ...]).validate_python(
        payload.get("assets")
    )
    payload["source_lineage"] = TypeAdapter(tuple[YouTubeSourceReference, ...]).validate_python(
        payload.get("source_lineage", ())
    )
    payload["limitations"] = tuple(payload.get("limitations", ()))
    payload["package_sha256"] = youtube_preview_package_digest(payload)
    return YouTubePreviewPackageV1.model_validate(payload)


def canonical_youtube_preview_json(value: YouTubePreviewPackageV1) -> str:
    """Serialize a verified package manifest deterministically."""

    return _canonical(value)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_file(root: Path, relative: str) -> Path:
    resolved_root = root.resolve(strict=True)
    try:
        resolved = (resolved_root / relative).resolve(strict=True)
        resolved.relative_to(resolved_root)
    except (FileNotFoundError, ValueError) as exc:
        raise YouTubePreviewViolation("package file is missing or escapes its root") from exc
    if not resolved.is_file():
        raise YouTubePreviewViolation("package path must resolve to a regular file")
    return resolved


def _package_asset(asset: ProgrammeBuildAsset) -> YouTubePackageAsset:
    return YouTubePackageAsset(
        asset_id=asset.asset_id,
        role=asset.role,
        original_filename=asset.filename,
        package_filename=f"assets/{asset.filename}",
        media_type=asset.media_type,
        artifact_sha256=asset.artifact_sha256,
        byte_length=asset.byte_length,
        delivery_class=asset.delivery_class,
        source_asset_ids=asset.source_asset_ids,
        publication_targets=asset.publication_targets,
        visual_intent=asset.visual_intent,
        cymatics_source_class=asset.cymatics_source_class,
        spoken_content=asset.spoken_content,
    )


def _select_upload(
    manifest: ProgrammeBuildManifestV1,
    upload_asset_id: str,
) -> tuple[ProgrammeBuildAsset, tuple[ProgrammeBuildAsset, ...]]:
    by_id = {item.asset_id: item for item in manifest.passport.assets}
    try:
        upload = by_id[upload_asset_id]
    except KeyError as exc:
        raise YouTubePreviewViolation(
            "upload asset is not present in the programme candidate"
        ) from exc
    if (
        upload.role not in _VIDEO_ROLES
        or upload.delivery_class is not DeliveryClass.PLATFORM_TRANSCODED_PREVIEW
        or "youtube" not in upload.publication_targets
    ):
        raise YouTubePreviewViolation("upload asset is not an approved YouTube preview")
    linked_ids = tuple(
        value
        for value in (
            upload.caption_asset_id,
            upload.transcript_asset_id,
            upload.static_alternative_asset_id,
        )
        if value is not None
    )
    companions = tuple(by_id[asset_id] for asset_id in linked_ids)
    return upload, companions


def _manifest_body(
    package_id: str,
    manifest: ProgrammeBuildManifestV1,
    upload: ProgrammeBuildAsset,
    companions: tuple[ProgrammeBuildAsset, ...],
) -> dict[str, object]:
    by_id = {item.asset_id: item for item in manifest.passport.assets}
    assets = tuple(
        sorted(
            (_package_asset(upload), *map(_package_asset, companions)),
            key=lambda item: item.asset_id,
        )
    )
    lineage = tuple(
        YouTubeSourceReference(
            asset_id=by_id[asset_id].asset_id,
            role=by_id[asset_id].role,
            filename=by_id[asset_id].filename,
            artifact_sha256=by_id[asset_id].artifact_sha256,
            byte_length=by_id[asset_id].byte_length,
        )
        for asset_id in sorted(upload.source_asset_ids)
    )
    return {
        "package_id": package_id,
        "source_build_id": manifest.build_id,
        "source_build_manifest_sha256": manifest.build_manifest_sha256,
        "source_public_projection_sha256": manifest.public_projection.public_projection_sha256,
        "passport_sha256": manifest.passport.passport_sha256,
        "programme_id": manifest.passport.programme_id,
        "programme_version": manifest.passport.programme_version,
        "upload_asset_id": upload.asset_id,
        "caption_asset_id": upload.caption_asset_id,
        "transcript_asset_id": upload.transcript_asset_id,
        "static_alternative_asset_id": upload.static_alternative_asset_id,
        "visual_dose_receipt_sha256": upload.visual_dose_receipt_sha256,
        "assets": assets,
        "source_lineage": lineage,
        "limitations": manifest.public_projection.limitations,
    }


def _write_file(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    with path.open("rb") as handle:
        os.fsync(handle.fileno())


def build_youtube_preview_package(
    *,
    package_id: str,
    candidate_dir: Path,
    upload_asset_id: str,
    output_root: Path,
) -> Path:
    """Atomically derive and verify one local package from a programme candidate."""

    if PurePosixPath(package_id).name != package_id:
        raise YouTubePreviewViolation("package_id must be a single safe directory component")
    source_manifest = load_programme_candidate(candidate_dir)
    upload, companions = _select_upload(source_manifest, upload_asset_id)
    try:
        package_manifest = seal_youtube_preview_package(
            _manifest_body(package_id, source_manifest, upload, companions)
        )
    except ValidationError as exc:
        raise YouTubePreviewViolation("preview package manifest failed closed") from exc
    root = output_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / package_id
    if destination.exists():
        raise YouTubePreviewViolation("preview package destination already exists")
    temporary = Path(tempfile.mkdtemp(prefix=f".{package_id}.", dir=root))
    try:
        for asset in package_manifest.assets:
            source = _safe_file(candidate_dir, asset.original_filename)
            target = temporary / asset.package_filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            with target.open("rb") as handle:
                os.fsync(handle.fileno())
        _write_file(
            temporary / YOUTUBE_PREVIEW_FILENAME,
            canonical_youtube_preview_json(package_manifest).encode() + b"\n",
        )
        load_youtube_preview_package(temporary)
        temporary.rename(destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def load_youtube_preview_package(package_dir: Path) -> YouTubePreviewPackageV1:
    """Load a local package and independently verify its manifest and every byte."""

    if package_dir.is_symlink():
        raise YouTubePreviewViolation("preview package cannot be a symlink")
    try:
        package = package_dir.resolve(strict=True)
    except FileNotFoundError as exc:
        raise YouTubePreviewViolation("preview package is missing") from exc
    if not package.is_dir():
        raise YouTubePreviewViolation("preview package must be a directory")
    for path in package.rglob("*"):
        if path.is_symlink():
            raise YouTubePreviewViolation("preview package cannot contain symlinks")
    try:
        manifest = YouTubePreviewPackageV1.model_validate_json(
            _safe_file(package, YOUTUBE_PREVIEW_FILENAME).read_bytes()
        )
    except (ValidationError, OSError, ValueError) as exc:
        raise YouTubePreviewViolation("preview package metadata is invalid") from exc
    expected_files = {
        YOUTUBE_PREVIEW_FILENAME,
        *(item.package_filename for item in manifest.assets),
    }
    actual_files = {
        path.relative_to(package).as_posix() for path in package.rglob("*") if path.is_file()
    }
    if actual_files != expected_files:
        raise YouTubePreviewViolation("preview package has missing or unexpected files")
    for asset in manifest.assets:
        path = _safe_file(package, asset.package_filename)
        if _file_sha256(path) != asset.artifact_sha256 or path.stat().st_size != asset.byte_length:
            raise YouTubePreviewViolation(f"preview package bytes do not match: {asset.asset_id}")
    return manifest


__all__ = [
    "YOUTUBE_PLATFORM_BOUNDARY",
    "YOUTUBE_PREVIEW_AUTHORITY",
    "YOUTUBE_PREVIEW_FILENAME",
    "YOUTUBE_PREVIEW_SCHEMA_V1",
    "YOUTUBE_PREVIEW_STATE",
    "YouTubePackageAsset",
    "YouTubePreviewPackageV1",
    "YouTubePreviewViolation",
    "YouTubeSourceReference",
    "build_youtube_preview_package",
    "canonical_youtube_preview_json",
    "load_youtube_preview_package",
    "seal_youtube_preview_package",
    "youtube_preview_package_digest",
]
