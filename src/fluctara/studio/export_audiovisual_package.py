# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audiovisual review package provenance and custody
"""Package one frozen revision with explicit rights, claims and verified asset hashes."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import cast
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from fluctara.contracts.studio_audiovisual import (
    AUDIOVISUAL_RENDERER,
    FIELD_TURN_SECONDS,
    StudioAudiovisualSettings,
)
from fluctara.contracts.studio_export import StudioExportManifest, studio_export_manifest_digest
from fluctara.contracts.studio_project import StudioProjectContent
from fluctara.studio.export_codec import StudioExportRenderError

PACKAGE_SCHEMA = "fluctara.studio-audiovisual-package.v1"
PACKAGE_FILES = {
    "lossless_master": "master.nut",
    "upload": "upload.mp4",
    "preview": "preview.mp4",
    "poster": "poster.png",
    "audio_master": "audio.wav",
    "review_draft": "review.txt",
}
ASSET_FILES = frozenset({*PACKAGE_FILES.values(), "delivery.json"})


def _file_digest(path: Path, checkpoint: Callable[[], None]) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            checkpoint()
            digest.update(chunk)
    return digest.hexdigest()


def build_studio_audiovisual_package(
    manifest: StudioExportManifest,
    workspace: Path,
    observations: dict[str, object],
    *,
    checkpoint: Callable[[], None],
    max_package_bytes: int,
) -> Path:
    """Write an immutable offline review package from already decoded original assets.

    Parameters
    ----------
    manifest : StudioExportManifest
        Original saved audiovisual revision, renderer and exact scene clock.
    workspace : Path
        Private job directory containing the completed media and original master.wav.
    observations : dict[str, object]
        Actual codec/decode/screening observations from the owned media renderer.
    checkpoint : Callable[[], None]
        Raises on original job cancellation or deadline before any further work.
    max_package_bytes : int
        Explicit finite whole-package byte ceiling, at most the codec kernel bound.

    Returns
    -------
    Path
        Complete exclusive package.zip in private job custody; no publication implied.

    Raises
    ------
    StudioExportRenderError
        Required media, ordinary-file custody or measured byte bounds disagree.
    ValueError
        Input manifest or whole-package bound is unsupported.

    Notes
    -----
    ZIP entries have fixed timestamps and permissions. Encoder identity and actual
    byte hashes remain explicit; this does not promise cross-platform encoded equality.

    ``Exception`` — Cancellation or storage work fails; existing and partial files
    are preserved.
    """
    settings = manifest.settings
    if not isinstance(settings, StudioAudiovisualSettings):
        raise ValueError("A review package needs its explicit audiovisual manifest")
    if type(max_package_bytes) is not int or not 1 <= max_package_bytes <= 2**32 + 65536:
        raise ValueError("Invalid audiovisual package byte bound")
    content = manifest.portable.content()
    title = content.title
    duration = f"{manifest.frame_count}/{manifest.sample_rate_hz} seconds"
    review = (
        "Offline audiovisual review draft — publication requires owner approval\n\n"
        f"Title draft: {title}\n\n"
        "Description draft:\n"
        f"{title}\nOriginal duration: {duration}.\n"
        "Computed artistic fields accompany the original saved audio. "
        "No medical, therapeutic, personal outcome or calibrated display claim is made.\n"
        "Platform transcoding and viewer hardware do not preserve calibrated delivery.\n\n"
        f"Saved revision: {manifest.revision}; input SHA-256: "
        f"{studio_export_manifest_digest(manifest)}\n"
        f"Scene mapping: video k → floor(k * {manifest.sample_rate_hz} * "
        f"{settings.video.frame_rate.denominator} / {settings.video.frame_rate.numerator}) "
        "original audio frames; see delivery.json for exact cues and source hashes.\n"
        f"Decorative field turn period: {FIELD_TURN_SECONDS} seconds.\n"
        "Review source permissions, attribution, title, description "
        "and actual media before upload.\n"
        "The AAC upload/preview audio is compressed; master.nut retains exact original PCM.\n"
    )
    with (workspace / "review.txt").open("x", encoding="utf-8") as output:
        output.write(review)
    assets: list[dict[str, object]] = []
    sources: dict[str, Path] = {}
    for role, filename in PACKAGE_FILES.items():
        path = workspace / ("master.wav" if role == "audio_master" else filename)
        if not path.is_file() or path.is_symlink():
            raise StudioExportRenderError("An audiovisual package asset is unavailable")
        size = path.stat().st_size
        if not 1 <= size <= max_package_bytes:
            raise StudioExportRenderError("An audiovisual asset exceeds its package byte bound")
        sources[filename] = path
        assets.append(
            {
                "role": role,
                "file": filename,
                "bytes": size,
                "sha256": _file_digest(path, checkpoint),
            }
        )
    delivery = {
        "schema_version": PACKAGE_SCHEMA,
        "publication_state": "offline_candidate_not_published",
        "input_manifest": manifest.model_dump(mode="json"),
        "input_manifest_sha256": studio_export_manifest_digest(manifest),
        "field_renderer": AUDIOVISUAL_RENDERER,
        "frame_mapping": {
            "video_count": (
                "ceil(audio_frames * fps_numerator / (sample_rate_hz * fps_denominator))"
            ),
            "audio_frame": (
                "min(audio_frames-1, floor(k * sample_rate_hz * fps_denominator / fps_numerator))"
            ),
            "turn_period_seconds": FIELD_TURN_SECONDS,
            "seed_initial_turns": "unsigned_seed / 4294967296",
            "scene_time": "original audio-frame clock relative to the selected cue",
        },
        "colour": {
            "lossless_master": "Exact original full-range 8-bit RGB palette values",
            "palette_transfer": "sRGB declaration; NUT does not embed colour-profile tags",
            "mp4": "H.264 yuv420p with BT.709 primaries, transfer and matrix tags",
            "physical_display_qualification": False,
        },
        "duration": {
            "audio_frames": manifest.frame_count,
            "sample_rate_hz": manifest.sample_rate_hz,
        },
        "source_attribution": {
            "original_project_sha256": manifest.portable.sha256,
            "renderer_source_sha256": manifest.renderer.source_sha256,
            "runtime_dependency_sha256": manifest.renderer.dependency_sha256,
            "renderer_licence": "AGPL-3.0-or-later; commercial licence available",
            "renderer_copyright": "Miroslav Šotek; concepts 1996–2026, code 2020–2026",
            "linked_source_refs": (
                [ref.model_dump(mode="json") for ref in content.source_refs]
                if isinstance(content, StudioProjectContent)
                else []
            ),
            "media_permissions": (
                "No additional distribution licence is granted by this receipt. "
                "Review original source permissions before publication."
            ),
        },
        "claim_labels": [
            "computed_artistic_visual",
            "no_medical_or_personal_outcome_claim",
            "no_display_calibration_or_tolerability_qualification",
            "publication_requires_owner_approval",
        ],
        "observations": observations,
        "assets": assets,
    }
    manifest_bytes = json.dumps(
        delivery, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    if len(manifest_bytes) > 1048576:
        raise StudioExportRenderError("Audiovisual delivery metadata exceeds its bound")
    with (workspace / "delivery.json").open("xb") as output:
        output.write(manifest_bytes)
    sources["delivery.json"] = workspace / "delivery.json"
    # Each fixed stored entry has a 50-byte ZIP64 local and at most 74-byte central header.
    # The maximum ZIP64 end records and ordinary end record occupy another 98 bytes.
    archive_overhead = 98 + sum(124 + 2 * len(name.encode("utf-8")) for name in sources)
    if sum(path.stat().st_size for path in sources.values()) + archive_overhead > max_package_bytes:
        raise StudioExportRenderError("Audiovisual package exceeds its whole-file byte bound")
    destination = workspace / "package.zip"
    with destination.open("xb") as raw:
        with ZipFile(raw, mode="w", compression=ZIP_STORED, allowZip64=True) as package:
            for filename, path in sorted(sources.items()):
                checkpoint()
                entry = ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
                entry.compress_type = ZIP_STORED
                entry.create_system = 3
                entry.external_attr = (stat.S_IFREG | 0o600) << 16
                with path.open("rb") as source, package.open(entry, "w", force_zip64=True) as asset:
                    for chunk in iter(lambda: source.read(65536), b""):
                        checkpoint()
                        asset.write(chunk)
                        if raw.tell() > max_package_bytes:
                            raise StudioExportRenderError("Audiovisual package exceeded its bound")
        raw.flush()
        os.fsync(raw.fileno())
    if destination.stat().st_size > max_package_bytes:
        raise StudioExportRenderError("Audiovisual archive directory exceeds its byte bound")
    verify_studio_audiovisual_package(
        destination, manifest, max_package_bytes=max_package_bytes, checkpoint=checkpoint
    )
    return destination


def verify_studio_audiovisual_package(
    path: Path,
    manifest: StudioExportManifest,
    *,
    max_package_bytes: int,
    checkpoint: Callable[[], None],
) -> dict[str, object]:
    """Verify a fixed-role archive and its original manifest without extracting any path.

    Parameters
    ----------
    path : Path
        Ordinary complete private package, already bound to the outer job's digest.
    manifest : StudioExportManifest
        Expected immutable input from authenticated job custody.
    max_package_bytes : int
        Finite whole archive ceiling, including uncompressed stored entries.
    checkpoint : Callable[[], None]
        Raises on cancellation or elapsed caller deadline during bounded reads.

    Returns
    -------
    dict[str, object]
        Verified delivery document; this check verifies custody, not new media decoding.

    Raises
    ------
    StudioExportRenderError
        Archive roles, storage, identity, lengths or any inner SHA-256 disagree.

    Notes
    -----
    ``Exception`` — Storage, archive parsing or caller cancellation fails.
    """
    if not path.is_file() or path.is_symlink() or path.stat().st_size > max_package_bytes:
        raise StudioExportRenderError("Audiovisual package custody is unavailable")
    with ZipFile(path) as package:
        entries = package.infolist()
        if len(entries) != len(ASSET_FILES) or {entry.filename for entry in entries} != ASSET_FILES:
            raise StudioExportRenderError("Audiovisual package roles differ from their contract")
        if (
            any(
                entry.compress_type != ZIP_STORED
                or entry.flag_bits & 1
                or not stat.S_ISREG(entry.external_attr >> 16)
                or entry.file_size != entry.compress_size
                for entry in entries
            )
            or sum(entry.file_size for entry in entries) > max_package_bytes
        ):
            raise StudioExportRenderError("Audiovisual package entries exceed their custody bound")
        if package.getinfo("delivery.json").file_size > 1048576:
            raise StudioExportRenderError("Audiovisual package metadata exceeds its bound")
        decoded: object = json.loads(package.read("delivery.json"))
        if (
            not isinstance(decoded, dict)
            or decoded.get("schema_version") != PACKAGE_SCHEMA
            or decoded.get("publication_state") != "offline_candidate_not_published"
            or decoded.get("input_manifest_sha256") != studio_export_manifest_digest(manifest)
            or decoded.get("input_manifest") != manifest.model_dump(mode="json")
            or not isinstance(decoded.get("assets"), list)
        ):
            raise StudioExportRenderError("Audiovisual package does not match its frozen input")
        assets = decoded["assets"]
        if len(assets) != len(PACKAGE_FILES):
            raise StudioExportRenderError("Audiovisual package asset records are incomplete")
        roles: set[str] = set()
        for item in assets:
            if not isinstance(item, dict):
                raise StudioExportRenderError("Audiovisual package asset record is malformed")
            role = item.get("role")
            if not isinstance(role, str) or role in roles or role not in PACKAGE_FILES:
                raise StudioExportRenderError("Audiovisual package asset role is invalid")
            roles.add(role)
            filename = PACKAGE_FILES[role]
            entry = package.getinfo(filename)
            if item.get("file") != filename or item.get("bytes") != entry.file_size:
                raise StudioExportRenderError("Audiovisual package asset declaration changed")
            digest = hashlib.sha256()
            with package.open(entry) as source:
                for chunk in iter(lambda: source.read(65536), b""):
                    checkpoint()
                    digest.update(chunk)
            if digest.hexdigest() != item.get("sha256"):
                raise StudioExportRenderError("Audiovisual package asset digest changed")
        return cast(dict[str, object], decoded)
