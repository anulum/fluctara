# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Governed procedural soundscape packages
"""Deterministic packaging for the Rust-owned procedural soundscape library."""

from __future__ import annotations

import hashlib
import io
import math
import struct
import zipfile
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.ambient_grains import (
    GRAIN_LIBRARY_CREST_AUTHORITY,
    MAX_ADMITTED_CREST_LINEAR,
    MAX_CLIP_PEAK,
    TARGET_CLIP_RMS,
    GrainLibrary,
    GrainLibraryCrest,
)
from fluctara.audio.ambient_granular import GrainSchedule, admissible_offsets
from fluctara.audio.ambient_headroom import (
    BED_TO_CARRIER_RATIO_STEP_DB,
    REFERENCE_BED_TO_CARRIER_RATIO_DB,
)
from fluctara.audio.quality import (
    AudioQualityViolation,
    QualityConfig,
    analyze_pcm,
    decode_wav,
    observe_codec_survival,
    require_quality,
)
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    EnvironmentalSourceParams,
    GranularSourceParams,
    ProceduralSoundscapeAssetParams,
)
from fluctara.canonical import (
    CANONICAL_DIGEST_FORMAT,
    bounded_value,
    canonical_digest,
    digest_json,
    document_json,
)
from fluctara.refusals import RequestRefusal

FloatArray = npt.NDArray[np.float64]
BuildPurpose = Literal["standalone_asset", "programme_mix"]

SOUNDSCAPE_LIBRARY_SCHEMA = "fluctara.soundscape-library.v1"
SOUNDSCAPE_LIBRARY_VERSION = "2026.07.30"
SOUNDSCAPE_PASSPORT_SCHEMA = "fluctara.soundscape-passport.v1"
ACTIVE_SOURCE_VERSION = "1.0.0"
EXTENDED_SOURCE_VERSION = "1.1.0"
GRANULAR_SOURCE_VERSION = "2.0.0"
GENERATOR_VERSION = "fluctara-procedural-environment-v1"
GRANULAR_GENERATOR_VERSION = "fluctara-granular-environment-v1"
GRANULAR_REFERENCE_OVERLAP = 16
GRANULAR_SHORT_GRAIN_MS = 1_200
GRANULAR_LONG_GRAIN_MS = 1_500
MAX_PACKAGE_SAMPLES = 2_000_000
MAX_RECEIPT_BYTES = 65_536
APPROVED_USE_WINDOW_SECONDS = 1_800
EXTENDED_USE_WINDOW_SECONDS = 28_800
_CODEC_VARIANTS: tuple[tuple[Literal[16, 24, 32], str], ...] = (
    (16, "wav_pcm_s16le"),
    (24, "wav_pcm_s24le"),
    (32, "wav_ieee_float32le"),
)


class SoundscapeSourceNotFoundError(KeyError):
    """No catalogue record has the requested source id and version.

    A ``KeyError`` subclass, so existing lookups keep catching it; unlike a plain
    ``KeyError`` its text is the sentence itself, without the quotes ``KeyError`` adds,
    so it can be shown to a caller as written.
    """

    def __str__(self) -> str:
        """Return the sentence without ``KeyError`` quoting."""
        return str(self.args[0]) if self.args else "soundscape source version not found"


@dataclass(frozen=True)
class CatalogueRecord:
    """Python mirror of one immutable source-version identity."""

    source_id: str
    version: str
    lifecycle: Literal["active", "withdrawn", "superseded", "pending_material"]
    kind: Literal["rain", "forest", "stream", "ocean", "wind", "fire", "night"]
    title: str
    seed: int
    supersedes: str | None = None
    superseded_by: str | None = None
    approved_use_window_seconds: int = APPROVED_USE_WINDOW_SECONDS
    source_class: Literal["procedural_synthetic", "granular_recorded"] = "procedural_synthetic"
    generator_algorithm: str = GENERATOR_VERSION
    third_party_assets: bool = False
    field_recording: bool = False
    loop_strategy: str = "absolute_frame_continuation_without_loop"
    grain_duration_ms: int | None = None
    overlap: int | None = None

    def public_dict(self) -> dict[str, Any]:
        """Return truthful catalogue metadata without inventing capture claims."""
        document: dict[str, Any] = {
            "schema_version": SOUNDSCAPE_LIBRARY_SCHEMA,
            "library_version": SOUNDSCAPE_LIBRARY_VERSION,
            "source_id": self.source_id,
            "version": self.version,
            "lifecycle": self.lifecycle,
            "supersedes": self.supersedes,
            "superseded_by": self.superseded_by,
            "kind": self.kind,
            "title": self.title,
            "source_class": self.source_class,
            "generator_algorithm": self.generator_algorithm,
            "seed": self.seed,
            "third_party_assets": self.third_party_assets,
            "field_recording": self.field_recording,
            "capture_location": None,
            "microphone": None,
            "approved_use_window_seconds": self.approved_use_window_seconds,
            "loop_points": None,
            "loop_strategy": self.loop_strategy,
            "default_exclusions": [
                "sudden_thunder",
                "alarms",
                "voices",
                "wildlife_distress",
                "startling_events",
            ],
            "codec_variants": [
                "wav_pcm_s16le",
                "wav_pcm_s24le",
                "wav_ieee_float32le",
            ],
        }
        if (
            self.source_class == "granular_recorded"
            and self.grain_duration_ms is not None
            and self.overlap is not None
        ):
            document["granular_schedule"] = {
                "grain_duration_ms": self.grain_duration_ms,
                "overlap": self.overlap,
                "supported_sample_rates_hz": [44_100, 48_000],
            }
            document["level_profile"] = {
                "target_clip_rms_millionths": round(TARGET_CLIP_RMS * 1_000_000),
                "max_clip_peak_millionths": round(MAX_CLIP_PEAK * 1_000_000),
                "max_admitted_crest_millidb": round(
                    20.0 * math.log10(MAX_ADMITTED_CREST_LINEAR) * 1_000.0
                ),
                "reference_bed_to_carrier_ratio_db": int(REFERENCE_BED_TO_CARRIER_RATIO_DB),
                "ratio_step_db": int(BED_TO_CARRIER_RATIO_STEP_DB),
                "ratio_min_db": -22,
                "ratio_max_db": -7,
                "crest_authority": "pending_verified_material_library_not_session_peak_bound",
            }
        return document


@dataclass(frozen=True)
class SoundscapePackageRequest:
    """Bounded deterministic package request."""

    source_id: str
    source_version: str = ACTIVE_SOURCE_VERSION
    sample_rate_hz: int = 48_000
    start_frame: int = 0
    frame_count: int = 48_000
    purpose: BuildPurpose = "standalone_asset"


@dataclass(frozen=True)
class SoundscapePackage:
    """Deterministic archive plus its parsed passport."""

    archive: bytes
    passport: dict[str, Any]
    archive_sha256: str


_ACTIVE_SOURCES = (
    CatalogueRecord(
        "procedural-gentle-rain",
        ACTIVE_SOURCE_VERSION,
        "active",
        "rain",
        "Gentle procedural rain",
        0xA11CE001,
        supersedes="0.9.0",
    ),
    CatalogueRecord(
        "procedural-gentle-forest",
        ACTIVE_SOURCE_VERSION,
        "active",
        "forest",
        "Gentle procedural forest texture",
        0xA11CE002,
    ),
    CatalogueRecord(
        "procedural-gentle-stream",
        ACTIVE_SOURCE_VERSION,
        "active",
        "stream",
        "Gentle procedural stream",
        0xA11CE003,
    ),
    CatalogueRecord(
        "procedural-gentle-ocean",
        ACTIVE_SOURCE_VERSION,
        "active",
        "ocean",
        "Gentle procedural ocean swell",
        0xA11CE004,
    ),
    CatalogueRecord(
        "procedural-gentle-wind",
        ACTIVE_SOURCE_VERSION,
        "active",
        "wind",
        "Gentle procedural wind",
        0xA11CE005,
    ),
    CatalogueRecord(
        "procedural-gentle-fire",
        ACTIVE_SOURCE_VERSION,
        "active",
        "fire",
        "Gentle procedural hearth texture",
        0xA11CE006,
    ),
    CatalogueRecord(
        "procedural-gentle-night",
        ACTIVE_SOURCE_VERSION,
        "active",
        "night",
        "Gentle procedural night texture",
        0xA11CE007,
    ),
)
_EXTENDED_SOURCES = tuple(
    CatalogueRecord(
        record.source_id,
        EXTENDED_SOURCE_VERSION,
        "active",
        record.kind,
        record.title,
        record.seed,
        supersedes=ACTIVE_SOURCE_VERSION,
        approved_use_window_seconds=EXTENDED_USE_WINDOW_SECONDS,
    )
    for record in _ACTIVE_SOURCES
)
_GRANULAR_SOURCES = (
    CatalogueRecord(
        "granular-gentle-rain",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "rain",
        "Gentle granular rain",
        0x6A4A0001,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_SHORT_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-forest",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "forest",
        "Gentle granular forest ambience",
        0x6A4A0002,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_LONG_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-stream",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "stream",
        "Gentle granular stream",
        0x6A4A0003,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_SHORT_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-ocean",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "ocean",
        "Gentle granular ocean swell",
        0x6A4A0004,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_LONG_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-wind",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "wind",
        "Gentle granular wind",
        0x6A4A0005,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_LONG_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-fire",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "fire",
        "Gentle granular hearth",
        0x6A4A0006,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_LONG_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
    CatalogueRecord(
        "granular-gentle-night",
        GRANULAR_SOURCE_VERSION,
        "pending_material",
        "night",
        "Gentle granular night ambience",
        0x6A4A0007,
        source_class="granular_recorded",
        generator_algorithm=GRANULAR_GENERATOR_VERSION,
        third_party_assets=True,
        field_recording=True,
        loop_strategy="absolute_frame_grain_lattice_without_loop",
        grain_duration_ms=GRANULAR_LONG_GRAIN_MS,
        overlap=GRANULAR_REFERENCE_OVERLAP,
    ),
)
_CATALOGUE = (
    CatalogueRecord(
        "procedural-gentle-rain",
        "0.9.0",
        "withdrawn",
        "rain",
        "Gentle procedural rain",
        0xA11CE001,
        superseded_by=ACTIVE_SOURCE_VERSION,
    ),
    *_ACTIVE_SOURCES,
)


def list_soundscape_sources(
    *,
    include_withdrawn: bool = False,
    include_extended: bool = False,
    include_granular: bool = False,
) -> list[dict[str, Any]]:
    """List active procedural sources and optionally withdrawn, extended, or granular records."""
    records: list[CatalogueRecord] = [
        record
        for record in ((*_CATALOGUE, *_EXTENDED_SOURCES) if include_extended else _CATALOGUE)
        if include_withdrawn or record.lifecycle == "active"
    ]
    if include_granular:
        records.extend(_GRANULAR_SOURCES)
    return [record.public_dict() for record in records]


def get_soundscape_source(source_id: str, version: str) -> dict[str, Any]:
    """Return one exact version without silently following supersession."""
    record = _find_record(source_id, version)
    return record.public_dict()


@dataclass(frozen=True)
class BoundGranularSource:
    """Granular catalogue record bound to one verified in-memory :class:`GrainLibrary`."""

    record: dict[str, Any]
    mixer_source: EnvironmentalSourceParams
    crest: GrainLibraryCrest
    schedule: GrainSchedule
    sample_rate_hz: int


def bind_granular_catalogue_source(
    source_id: str,
    library: GrainLibrary,
    *,
    version: str = GRANULAR_SOURCE_VERSION,
) -> BoundGranularSource:
    """Bind one granular catalogue source to a verified in-memory grain library.

    Computes the hop-aligned grain length for ``library.sample_rate_hz``, verifies
    at least one clip can supply a whole grain, publishes the library's material
    crest onto the returned record copy, and builds mixer-ready parameters without
    altering the immutable catalogue or promoting ``pending_material`` to ``active``.
    """
    record = _find_record(source_id, version)
    if (
        record.source_class != "granular_recorded"
        or record.grain_duration_ms is None
        or record.overlap is None
    ):
        raise RequestRefusal("catalogue_record_is_not_granular")
    if library.sample_rate_hz not in (44_100, 48_000):
        raise RequestRefusal("granular_sample_rate_not_supported")
    requested = max(1, (record.grain_duration_ms * library.sample_rate_hz + 500) // 1_000)
    hop = max(1, -(-requested // record.overlap))
    schedule = GrainSchedule(grain_frames=hop * record.overlap, overlap=record.overlap)
    admissible_offsets(library, schedule.grain_frames)
    crest = library.crest()
    bound_dict = record.public_dict()
    level_profile = dict(bound_dict["level_profile"])
    level_profile["target_clip_rms_millionths"] = round(crest.target_clip_rms_linear * 1_000_000)
    level_profile["published_material_crest_millidb"] = round(
        crest.material_crest_factor_db * 1_000.0
    )
    level_profile["library_samples_sha256"] = library.samples_sha256
    level_profile["crest_authority"] = GRAIN_LIBRARY_CREST_AUTHORITY
    bound_dict["level_profile"] = level_profile
    mixer_source = EnvironmentalSourceParams(
        kind=record.kind,
        source_id=record.source_id,
        source_version=GRANULAR_GENERATOR_VERSION,
        seed=record.seed,
        granular=GranularSourceParams(
            library_id=library.library_id,
            library_version=library.library_version,
            library_samples_sha256=library.samples_sha256,
            grain_frames=schedule.grain_frames,
            overlap=schedule.overlap,
        ),
    )
    return BoundGranularSource(
        record=bound_dict,
        mixer_source=mixer_source,
        crest=crest,
        schedule=schedule,
        sample_rate_hz=library.sample_rate_hz,
    )


def build_soundscape_package(
    request: SoundscapePackageRequest,
    *,
    environmental_mix_receipt: dict[str, Any] | None = None,
) -> SoundscapePackage:
    """Build, quality-gate, and package one deterministic procedural source."""
    source = _find_record(request.source_id, request.source_version)
    _validate_request(request, source)
    pcm, rust_manifest = AudioSynthesizer(request.sample_rate_hz).procedural_soundscape_asset(
        ProceduralSoundscapeAssetParams(
            source_id=request.source_id,
            source_version=request.source_version,
            start_frame=request.start_frame,
            frame_count=request.frame_count,
        )
    )
    _verify_rust_build(request, source, pcm, rust_manifest)

    frame_major = pcm.astype(np.float64).reshape(-1, 1)
    quality_config = QualityConfig(
        sample_rate_hz=request.sample_rate_hz,
        high_band_hz=min(16_000.0, request.sample_rate_hz * 0.45),
        max_true_peak_dbtp=-1.0,
        max_abs_dc_linear=0.125,
        max_silence_fraction=0.99,
        reject_polarity_warning=False,
        expected_audio_sha256=_plain_pcm_sha256(pcm),
    )
    quality_report = analyze_pcm(frame_major, quality_config)
    require_quality(quality_report)

    carrier_integrity = _carrier_integrity(
        request,
        rust_manifest,
        environmental_mix_receipt,
    )
    audio_files: dict[str, bytes] = {}
    codec_observations: list[dict[str, Any]] = []
    for bit_depth, codec_id in _CODEC_VARIANTS:
        name = f"{request.source_id}-{request.source_version}-{bit_depth}bit.wav"
        payload = encode_mono_wav(pcm, request.sample_rate_hz, bit_depth)
        decoded, fmt = decode_wav(payload)
        observation = observe_codec_survival(frame_major, decoded)
        codec_observations.append(
            {
                "codec_id": codec_id,
                "file_name": name,
                "container_sha256": hashlib.sha256(payload).hexdigest(),
                "audio_format": fmt["audio_format"],
                "bit_depth": fmt["bit_depth"],
                "channels": fmt["channels"],
                "sample_rate_hz": fmt["sample_rate"],
                "survival_observation": observation,
                "authority": "decoded_pcm_difference_only_not_perceptual_transparency",
            }
        )
        audio_files[name] = payload

    passport_core: dict[str, Any] = {
        "schema_version": SOUNDSCAPE_PASSPORT_SCHEMA,
        "canonical_format": PASSPORT_CANONICAL_FORMAT,
        "library_version": SOUNDSCAPE_LIBRARY_VERSION,
        "authority": (
            "objective procedural asset evidence; not field-recording, audibility, "
            "comfort, non-interference, safety, or therapeutic evidence"
        ),
        "request": {
            "source_id": request.source_id,
            "source_version": request.source_version,
            "sample_rate_hz": request.sample_rate_hz,
            "start_frame": request.start_frame,
            "frame_count": request.frame_count,
            "purpose": request.purpose,
        },
        "rust_build_manifest": rust_manifest,
        "quality_report": quality_report,
        "codec_variants": codec_observations,
        "carrier_integrity": carrier_integrity,
        "files": [
            {
                "name": name,
                "sha256": hashlib.sha256(payload).hexdigest(),
                "size_bytes": len(payload),
            }
            for name, payload in sorted(audio_files.items())
        ],
        "passed": True,
        "violations": [],
    }
    passport = passport_core | {"passport_sha256": _canonical_digest(passport_core)}
    passport_bytes = _canonical_json(passport)
    archive = _deterministic_zip(audio_files | {"soundscape_passport.json": passport_bytes})
    return SoundscapePackage(
        archive=archive,
        passport=passport,
        archive_sha256=hashlib.sha256(archive).hexdigest(),
    )


def encode_mono_wav(
    samples: npt.NDArray[np.floating[Any]],
    sample_rate_hz: int,
    bit_depth: Literal[16, 24, 32],
) -> bytes:
    """Encode bounded mono PCM to deterministic little-endian RIFF/WAVE."""
    pcm = np.asarray(samples, dtype=np.float32)
    if pcm.ndim != 1 or not pcm.size or pcm.size > MAX_PACKAGE_SAMPLES:
        raise RequestRefusal("samples must be a non-empty bounded mono array")
    if not np.isfinite(pcm).all():
        raise RequestRefusal("samples must contain only finite values")
    if not 8_000 <= sample_rate_hz <= 192_000:
        raise RequestRefusal("sample_rate_hz must be in 8000..=192000")
    if bit_depth == 16:
        audio_format = 1
        whole: npt.NDArray[np.float32] = np.clip(pcm * 32767.0, -32768.0, 32767.0)
        data = whole.astype("<i2").tobytes()
    elif bit_depth == 24:
        audio_format = 1
        quantized = np.clip(pcm * 8_388_607.0, -8_388_608.0, 8_388_607.0).astype(np.int32)
        raw = quantized.astype(np.uint32) & 0xFFFFFF
        packed = np.empty((raw.size, 3), dtype=np.uint8)
        packed[:, 0] = (raw & 0xFF).astype(np.uint8)
        packed[:, 1] = ((raw >> 8) & 0xFF).astype(np.uint8)
        packed[:, 2] = ((raw >> 16) & 0xFF).astype(np.uint8)
        data = packed.reshape(-1).tobytes()
    elif bit_depth == 32:
        audio_format = 3
        data = pcm.astype("<f4").tobytes()
    else:
        raise RequestRefusal("bit_depth must be 16, 24, or 32")
    bytes_per_sample = bit_depth // 8
    byte_rate = sample_rate_hz * bytes_per_sample
    fmt = struct.pack(
        "<HHIIHH",
        audio_format,
        1,
        sample_rate_hz,
        byte_rate,
        bytes_per_sample,
        bit_depth,
    )
    return (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVEfmt "
        + struct.pack("<I", len(fmt))
        + fmt
        + b"data"
        + struct.pack("<I", len(data))
        + data
    )


def _find_record(source_id: str, version: str) -> CatalogueRecord:
    """Validate the source identifier and find the requested soundscape version."""
    if (
        not source_id
        or len(source_id) > 128
        or any(
            not (character.isascii() and (character.isalnum() or character in "-_."))
            for character in source_id
        )
    ):
        raise RequestRefusal("invalid source_id")
    if (
        not version
        or len(version) > 128
        or any(
            not (character.isascii() and (character.isalnum() or character in "-_."))
            for character in version
        )
    ):
        raise RequestRefusal("invalid source_version")
    for record in (*_CATALOGUE, *_EXTENDED_SOURCES, *_GRANULAR_SOURCES):
        if record.source_id == source_id and record.version == version:
            return record
    raise SoundscapeSourceNotFoundError("soundscape source version not found")


def _validate_request(request: SoundscapePackageRequest, source: CatalogueRecord) -> None:
    """Require an active source and enforce its approved use window for the render."""
    if source.lifecycle != "active":
        raise RequestRefusal(f"soundscape source version is {source.lifecycle}")
    if not 8_000 <= request.sample_rate_hz <= 192_000:
        raise RequestRefusal("sample_rate_hz must be in 8000..=192000")
    if request.start_frame < 0:
        raise RequestRefusal("start_frame must be non-negative")
    if not 1 <= request.frame_count <= MAX_PACKAGE_SAMPLES:
        raise RequestRefusal("frame_count must be in 1..=2,000,000")
    end_frame = request.start_frame + request.frame_count
    if end_frame > source.approved_use_window_seconds * request.sample_rate_hz:
        raise RequestRefusal("render exceeds the approved use window")


def _verify_rust_build(
    request: SoundscapePackageRequest,
    source: CatalogueRecord,
    pcm: npt.NDArray[np.float32],
    manifest: dict[str, Any],
) -> None:
    """Check the native build manifest against the authoritative soundscape evidence."""
    rust_source = manifest.get("source")
    provenance = rust_source.get("provenance") if isinstance(rust_source, dict) else None
    safety = rust_source.get("safety") if isinstance(rust_source, dict) else None
    expected_digest = _rust_pcm_sha256(pcm)
    unsafe = not isinstance(safety, dict) or any(
        safety.get(label) is not False
        for label in (
            "sudden_thunder",
            "alarms",
            "voices",
            "wildlife_distress",
            "startling_events",
        )
    )
    if (
        manifest.get("schema_version") != "fluctara.soundscape-build-manifest.v1"
        or manifest.get("passed") is not True
        or manifest.get("violations") != []
        or manifest.get("source_pcm_sha256") != expected_digest
        or manifest.get("sample_rate_hz") != request.sample_rate_hz
        or manifest.get("start_frame") != request.start_frame
        or manifest.get("frame_count") != request.frame_count
        or not isinstance(rust_source, dict)
        or rust_source.get("source_id") != source.source_id
        or rust_source.get("version") != source.version
        or rust_source.get("seed") != source.seed
        or rust_source.get("lifecycle") != "active"
        or not isinstance(provenance, dict)
        or provenance.get("source_class") != "procedural_synthetic"
        or provenance.get("field_recording") is not False
        or provenance.get("third_party_assets") is not False
        or unsafe
    ):
        raise RuntimeError("authoritative soundscape build evidence mismatch")


def _carrier_integrity(
    request: SoundscapePackageRequest,
    rust_manifest: dict[str, Any],
    receipt: dict[str, Any] | None,
) -> dict[str, Any]:
    """Require a mix receipt for programme use and reject one for a standalone asset."""
    if request.purpose == "standalone_asset":
        if receipt is not None:
            raise RequestRefusal("standalone_asset requests must not attach a carrier receipt")
        return {
            "required_for_programme_mix": True,
            "status": "not_assessed_standalone_asset",
            "receipt_sha256": None,
            "boundary": "package_is_not_qualified_for_programme_mix_or_unchanged_impact",
        }
    if receipt is None:
        raise RequestRefusal("programme_mix requires an environmental mix receipt")
    encoded = _canonical_json(receipt)
    if len(encoded) > MAX_RECEIPT_BYTES:
        raise RequestRefusal("environmental mix receipt exceeds 65,536 bytes")
    try:
        from fluctara_engine import py_verify_environmental_mix_receipt
    except ImportError as exc:
        raise RuntimeError("environmental mix receipt verifier unavailable") from exc
    source = rust_manifest["source"]
    if (
        py_verify_environmental_mix_receipt(encoded.decode("utf-8")) is not True
        or receipt.get("passed") is not True
        or not isinstance(receipt.get("source"), dict)
        or receipt["source"].get("source_id") != request.source_id
        or receipt["source"].get("source_version") != source.get("generator_algorithm")
        or receipt["source"].get("seed") != source.get("seed")
        or receipt.get("current_source_sha256") != rust_manifest.get("source_pcm_sha256")
    ):
        raise AudioQualityViolation("carrier integrity receipt does not bind this source build")
    return {
        "required_for_programme_mix": True,
        "status": "verified_objective_signal_preservation_only",
        "receipt_sha256": receipt.get("receipt_sha256"),
        "boundary": "not_audibility_unchanged_impact_hardware_or_therapeutic_evidence",
    }


def _rust_pcm_sha256(samples: npt.NDArray[np.float32]) -> str:
    """Hash the sample count followed by the PCM bytes in the Rust renderer’s format."""
    hasher = hashlib.sha256()
    hasher.update(struct.pack("<Q", int(samples.size)))
    hasher.update(np.asarray(samples, dtype="<f4", order="C").tobytes(order="C"))
    return hasher.hexdigest()


def _plain_pcm_sha256(samples: npt.NDArray[np.float32]) -> str:
    """Hash the contiguous little-endian float32 samples without a length prefix."""
    return hashlib.sha256(
        np.asarray(samples, dtype="<f4", order="C").tobytes(order="C")
    ).hexdigest()


#: The rule and the reasoning behind it live in :mod:`fluctara.canonical`. This
#: name is kept so readers of a stored passport still find the format it names.
PASSPORT_CANONICAL_FORMAT = CANONICAL_DIGEST_FORMAT

#: The passport document keeps real numbers; only the hashed form is bounded.
#: Both encodings live in :mod:`fluctara.canonical` so that this module and the
#: quality receipt cannot drift apart under the same format name again.
_canonical_value = bounded_value
_passport_json = digest_json
_canonical_digest = canonical_digest


def _canonical_json(value: Any) -> bytes:
    """Serialise a document exactly as its consumer expects to read it.

    This is not only a digest helper: the environmental mix receipt is handed to
    the Rust verifier through it, so the encoding must stay the document the
    verifier was written against. Bounding floats here turns numbers into
    strings and the verifier rejects the receipt.
    """
    return document_json(value)


def _deterministic_zip(files: dict[str, bytes]) -> bytes:
    """Pack sorted files into an uncompressed ZIP archive with fixed entry timestamps."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, payload in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_STORED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, payload)
    return buffer.getvalue()
