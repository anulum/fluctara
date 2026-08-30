# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual film provenance
"""Hash-bound provenance and release verification for local channel films."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

from fluctara.audiovisual.film_timeline import FilmProfile

FILM_MANIFEST_SCHEMA = "fluctara.channel-film-manifest.v1"
PUBLICATION_STATES = frozenset(
    {"offline_candidate_not_published", "verification_draft_not_releasable"}
)
REQUIRED_ROLES = frozenset(
    {
        "lossless_master",
        "platform_derivative",
        "captions",
        "transcript",
        "thumbnail",
        "static_alternative",
    }
)


class FilmManifestError(ValueError):
    """A film package whose recorded provenance or bytes do not agree."""


@dataclass(frozen=True)
class SourceRecord:
    """One code, font, capture or generated-input source."""

    source_id: str
    source_class: str
    path: str
    sha256: str
    rights_owner: str
    licence: str
    status_label: str


@dataclass(frozen=True)
class VisualEnvelope:
    """Measured whole-file visual-change summary."""

    frames_scanned: int
    maximum_mean_luma_step: float
    maximum_bright_area_step: float
    maximum_saturated_red_share: float
    passed: bool


@dataclass(frozen=True)
class AssetRecord:
    """One exact deliverable in a local film package."""

    role: str
    path: str
    sha256: str
    byte_length: int


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of one ordinary file."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def asset_record(package_root: Path, role: str, path: Path) -> AssetRecord:
    """Describe one package-contained asset by relative path and digest."""

    if not path.is_file() or path.is_symlink():
        raise FilmManifestError(f"{path} is not an ordinary film asset")
    try:
        relative = path.resolve().relative_to(package_root.resolve())
    except ValueError as exc:
        raise FilmManifestError("a film asset must stay inside its package") from exc
    return AssetRecord(
        role=role,
        path=relative.as_posix(),
        sha256=sha256_file(path),
        byte_length=path.stat().st_size,
    )


def write_film_manifest(
    package_root: Path,
    profile: FilmProfile,
    assets: tuple[AssetRecord, ...],
    sources: tuple[SourceRecord, ...],
    visual_envelope: VisualEnvelope,
    *,
    repository_commit: str,
    release_date: str,
    publication_state: str = "offline_candidate_not_published",
) -> Path:
    """Write a canonical, clock-free manifest for one exact package."""

    roles = {asset.role for asset in assets}
    missing = REQUIRED_ROLES - roles
    if missing:
        raise FilmManifestError(f"film package is missing roles: {sorted(missing)}")
    if len(repository_commit) != 40 or any(
        char not in "0123456789abcdef" for char in repository_commit
    ):
        raise FilmManifestError("repository commit must be a lowercase forty-digit SHA-1")
    if not release_date or not publication_state:
        raise FilmManifestError("release date and publication state are required")
    if not sources:
        raise FilmManifestError("film provenance needs at least one source")

    payload: dict[str, object] = {
        "schema": FILM_MANIFEST_SCHEMA,
        "film": {
            "slug": profile.slug,
            "title": profile.title,
            "status_label": profile.status_label,
            "width": profile.width,
            "height": profile.height,
            "frame_rate": profile.frame_rate,
            "frame_count": profile.frame_count,
            "duration_s": profile.duration_s,
            "vertical": profile.vertical,
        },
        "repository_commit": repository_commit,
        "release_date": release_date,
        "publication_state": publication_state,
        "assets": [asdict(asset) for asset in sorted(assets, key=lambda item: item.role)],
        "sources": [asdict(source) for source in sorted(sources, key=lambda item: item.source_id)],
        "visual_envelope": asdict(visual_envelope),
        "rights": {
            "owner": "Miroslav Šotek / Anulum",
            "public_derivative": "All rights reserved; exact upload requires owner approval",
            "third_party_assets": False,
        },
        "claims": {
            "platform_boundary": (
                "Platform transcoding and viewer hardware do not preserve calibrated delivery."
            ),
            "medical_boundary": (
                "No diagnosis, treatment, cure, prevention or personal outcome is claimed."
            ),
            "simulation_boundary": profile.status_label,
        },
        "accessibility": {
            "edited_captions": True,
            "plain_transcript": True,
            "static_alternative": True,
            "non_speech_cues": True,
        },
    }
    destination = package_root / "manifests" / "film-manifest.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return destination


def _object_mapping(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise FilmManifestError(f"{field} must be an object")
    return cast(dict[str, object], value)


def _object_list(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise FilmManifestError(f"{field} must be a list")
    return cast(list[object], value)


def verify_film_manifest(path: Path) -> dict[str, object]:
    """Verify schema, required roles, containment, sizes and every asset digest."""

    if not path.is_file():
        raise FilmManifestError("film manifest does not exist")
    try:
        decoded = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise FilmManifestError("film manifest is not valid JSON") from exc
    manifest = _object_mapping(decoded, "manifest")
    if manifest.get("schema") != FILM_MANIFEST_SCHEMA:
        raise FilmManifestError("film manifest schema is not supported")
    assets = _object_list(manifest.get("assets"), "assets")
    roles: set[str] = set()
    package_root = path.parent.parent.resolve()
    for raw in assets:
        asset = _object_mapping(raw, "asset")
        role = asset.get("role")
        relative = asset.get("path")
        expected_digest = asset.get("sha256")
        expected_size = asset.get("byte_length")
        if (
            not isinstance(role, str)
            or not isinstance(relative, str)
            or not isinstance(expected_digest, str)
            or not isinstance(expected_size, int)
        ):
            raise FilmManifestError("asset fields have invalid types")
        candidate = (package_root / relative).resolve()
        try:
            candidate.relative_to(package_root)
        except ValueError as exc:
            raise FilmManifestError("asset path escapes the package") from exc
        if not candidate.is_file() or candidate.is_symlink():
            raise FilmManifestError(f"film asset is missing: {relative}")
        if candidate.stat().st_size != expected_size:
            raise FilmManifestError(f"film asset size changed: {relative}")
        if sha256_file(candidate) != expected_digest:
            raise FilmManifestError(f"film asset digest changed: {relative}")
        roles.add(role)
    missing = REQUIRED_ROLES - roles
    if missing:
        raise FilmManifestError(f"film manifest is missing roles: {sorted(missing)}")

    sources = _object_list(manifest.get("sources"), "sources")
    if not sources:
        raise FilmManifestError("film manifest contains no provenance sources")
    envelope = _object_mapping(manifest.get("visual_envelope"), "visual_envelope")
    if envelope.get("passed") is not True:
        raise FilmManifestError("film did not pass its declared visual envelope")
    if manifest.get("publication_state") not in PUBLICATION_STATES:
        raise FilmManifestError("film manifest has an unsupported publication state")
    return manifest
