# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local Track Analysis
"""Bounded local analysis of caller-owned WAVE files.

The report contains objective engineering observations and optional programme
similarity triage. It is not a therapeutic-quality, efficacy, safety,
authorship, ownership, entitlement, or copyright verdict. Input bytes are read
from one local regular file, are not uploaded, and are not retained by this
module after the call returns.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from fluctara.audio.quality import QualityConfig, analyze_wav_quality, decode_wav
from fluctara.programmes.authenticity import verify_programme_audio

TRACK_ANALYSIS_SCHEMA = "fluctara.track-analysis-report.v1"
TRACK_ANALYSIS_ALGORITHM = "fluctara-local-track-analysis-v1"
MAX_TRACK_FILE_BYTES = 268_435_456
MAX_TRACK_DURATION_SECONDS = 7_200
MAX_TRACK_SEAMS = 128

_LIMITATIONS = (
    "Only RIFF/WAVE PCM16, PCM24, and IEEE-float32 inputs are decoded; "
    "no external codec or subprocess is invoked.",
    "Metrics are objective engineering observations, not therapeutic quality, "
    "efficacy, safety, or audibility evidence.",
    "Programme similarity is optional candidate triage and is not proof of "
    "authorship, ownership, purchase, entitlement, or copyright status.",
    "The report omits the local path and raw audio, but its content digest and "
    "optional fingerprint can still be identifying derivatives.",
)


class TrackAnalysisViolation(ValueError):
    """Raised when a local track or requested analysis bound fails closed."""


@dataclass(frozen=True)
class TrackAnalysisLimits:
    """Caller-tightenable resource limits for one local analysis.

    Attributes
    ----------
    max_file_bytes : int
        Largest accepted regular file in bytes, capped at 256 MiB.
    max_duration_seconds : int
        Largest decoded duration in seconds, capped at two hours.
    max_seam_frames : int
        Largest accepted count of caller-declared seam frames, capped at 128.
    """

    max_file_bytes: int = MAX_TRACK_FILE_BYTES
    max_duration_seconds: int = MAX_TRACK_DURATION_SECONDS
    max_seam_frames: int = MAX_TRACK_SEAMS

    def validate(self) -> None:
        """Reject limits that weaken the module caps or have ambiguous types."""
        if (
            isinstance(self.max_file_bytes, bool)
            or not isinstance(self.max_file_bytes, int)
            or not 44 <= self.max_file_bytes <= MAX_TRACK_FILE_BYTES
        ):
            raise TrackAnalysisViolation("max_file_bytes must be in 44..=268435456")
        if (
            isinstance(self.max_duration_seconds, bool)
            or not isinstance(self.max_duration_seconds, int)
            or not 1 <= self.max_duration_seconds <= MAX_TRACK_DURATION_SECONDS
        ):
            raise TrackAnalysisViolation("max_duration_seconds must be in 1..=7200")
        if (
            isinstance(self.max_seam_frames, bool)
            or not isinstance(self.max_seam_frames, int)
            or not 0 <= self.max_seam_frames <= MAX_TRACK_SEAMS
        ):
            raise TrackAnalysisViolation("max_seam_frames must be in 0..=128")


def _canonical_bytes(value: Mapping[str, Any]) -> bytes:
    """Encode sorted track metadata as compact UTF-8 JSON and reject non-finite numbers."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def _seal(value: dict[str, Any]) -> dict[str, Any]:
    """Copy the track report and attach a digest of its canonical representation."""
    sealed = cast(dict[str, Any], json.loads(_canonical_bytes(value)))
    sealed["report_sha256"] = hashlib.sha256(_canonical_bytes(sealed)).hexdigest()
    return sealed


def _read_regular_file(path: Path, maximum_bytes: int) -> bytes:
    """Read a nonempty regular file within the byte limit and close its descriptor on exit."""
    descriptor = -1
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise TrackAnalysisViolation("track input must be one regular local file")
        if metadata.st_size <= 0 or metadata.st_size > maximum_bytes:
            raise TrackAnalysisViolation("track input is empty or exceeds max_file_bytes")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            return stream.read(metadata.st_size)
    except OSError as exc:
        raise TrackAnalysisViolation(
            "track input cannot be opened as a regular local file"
        ) from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _validated_seams(values: Sequence[int], limit: int) -> tuple[int, ...]:
    """Require a bounded sequence of unique seam positions in increasing order."""
    seams = tuple(values)
    if len(seams) > limit:
        raise TrackAnalysisViolation("seam frame count exceeds max_seam_frames")
    if any(isinstance(value, bool) or not isinstance(value, int) for value in seams):
        raise TrackAnalysisViolation("seam frames must be integers")
    if list(seams) != sorted(set(seams)):
        raise TrackAnalysisViolation("seam frames must be unique and increasing")
    return seams


def _encoding(audio_format: int, bit_depth: int) -> str:
    """Map the WAVE format code and bit depth to the corresponding sample encoding."""
    encodings = {(1, 16): "pcm_s16le", (1, 24): "pcm_s24le", (3, 32): "ieee_float32le"}
    return encodings[(audio_format, bit_depth)]


def analyse_track(
    path: Path,
    *,
    seam_frames: Sequence[int] = (),
    reference: Mapping[str, Any] | None = None,
    revocations: Mapping[str, Any] | None = None,
    limits: TrackAnalysisLimits = TrackAnalysisLimits(),
) -> dict[str, Any]:
    """Analyse one local WAVE without upload or input retention.

    Parameters
    ----------
    path : Path
        Regular non-symlink local WAVE file.
    seam_frames : Sequence[int]
        Unique increasing frame indices whose discontinuities should be
        measured. Each index must leave two prior and one following frame.
        Optional.
    reference : Mapping[str, Any] | None
        Authenticated programme reference for optional local similarity triage.
        Optional.
    revocations : Mapping[str, Any] | None
        Authenticated revocation list paired with ``reference``.
        Optional.
    limits : TrackAnalysisLimits
        Resource bounds that may tighten, but never exceed, module caps.
        Optional.

    Returns
    -------
    dict[str, Any]
        Self-hashed report containing no path or raw audio bytes.

    Raises
    ------
    TrackAnalysisViolation
        If the file, media, limits, seam set, or optional reference fails
        closed.
    """
    limits.validate()
    seams = _validated_seams(seam_frames, limits.max_seam_frames)
    if reference is None and revocations is not None:
        raise TrackAnalysisViolation("revocations require an authenticated reference")
    wav_bytes = _read_regular_file(path, limits.max_file_bytes)
    try:
        samples, metadata = decode_wav(wav_bytes)
    except (TypeError, ValueError) as exc:
        raise TrackAnalysisViolation(
            "track must be supported PCM16, PCM24, or float32 RIFF/WAVE"
        ) from exc
    sample_rate_hz = metadata["sample_rate"]
    channels = metadata["channels"]
    frames = int(samples.shape[0])
    if not 8_000 <= sample_rate_hz <= 384_000:
        raise TrackAnalysisViolation("track sample rate must be in 8000..=384000 Hz")
    if channels not in {1, 2}:
        raise TrackAnalysisViolation("track must contain one or two channels")
    if frames == 0 or frames / sample_rate_hz > limits.max_duration_seconds:
        raise TrackAnalysisViolation("track is empty or exceeds max_duration_seconds")
    configuration = QualityConfig(
        sample_rate_hz=sample_rate_hz,
        high_band_hz=min(16_000.0, sample_rate_hz * 0.45),
    )
    try:
        quality = analyze_wav_quality(wav_bytes, configuration, boundaries=seams)
    except ValueError as exc:
        raise TrackAnalysisViolation("decoded track or seam set is invalid") from exc

    comparison = None
    if reference is not None:
        try:
            comparison = verify_programme_audio(reference, path, revocations)
        except ValueError as exc:
            raise TrackAnalysisViolation("programme comparison failed closed") from exc

    report = {
        "schema_id": TRACK_ANALYSIS_SCHEMA,
        "record_type": "local_track_analysis",
        "algorithm": TRACK_ANALYSIS_ALGORITHM,
        "authority": (
            "objective local engineering observations; no therapeutic quality, efficacy, "
            "safety, audibility, authorship, ownership, entitlement, or copyright verdict"
        ),
        "privacy": {
            "processing": "local_only",
            "network_requests": 0,
            "input_retention": "none_after_return",
            "path_in_report": False,
            "raw_audio_in_report": False,
            "derived_identifiers": ["source_container_sha256", "optional_audio_fingerprint"],
        },
        "limits": asdict(limits),
        "source": {
            "container": "riff_wave",
            "encoding": _encoding(metadata["audio_format"], metadata["bit_depth"]),
            "file_bytes": len(wav_bytes),
            "source_container_sha256": quality["source_container_sha256"],
            "sample_rate_hz": sample_rate_hz,
            "channels": channels,
            "frames": frames,
            "duration_s": quality["duration_s"],
        },
        "metrics": {
            "quality_algorithm": quality["algorithm"],
            "standards_conformance": quality["standards_conformance"],
            "loudness_method": quality["loudness_method"],
            "true_peak_method": quality["true_peak_method"],
            "integrated_lufs": quality["integrated_lufs"],
            "sample_peak_linear": quality["sample_peak_linear"],
            "true_peak_dbtp": quality["true_peak_dbtp"],
            "silence_fraction": quality["silence_fraction"],
            "channel_observations": quality["channel_observations"],
            "channel_pair_observations": quality["channel_pair_observations"],
            "spectral": {
                "centroid_hz": quality["spectral"]["centroid_hz"],
                "high_band_fraction": quality["spectral"]["high_band_fraction"],
                "window_frames": quality["spectral"]["window_frames"],
                "windows_observed": quality["spectral"]["windows_observed"],
            },
            "seams": quality["seams"],
            "engineering_flags": quality["violations"],
            "quality_configuration_sha256": quality["configuration_sha256"],
        },
        "programme_comparison": comparison,
        "limitations": _LIMITATIONS,
    }
    return _seal(report)


def verify_track_analysis_report(value: Mapping[str, Any]) -> bool:
    """Return whether a supported report's self-hash matches its content."""
    report = dict(value)
    digest = report.pop("report_sha256", None)
    if (
        set(report)
        != {
            "schema_id",
            "record_type",
            "algorithm",
            "authority",
            "privacy",
            "limits",
            "source",
            "metrics",
            "programme_comparison",
            "limitations",
        }
        or report.get("schema_id") != TRACK_ANALYSIS_SCHEMA
        or report.get("record_type") != "local_track_analysis"
        or report.get("algorithm") != TRACK_ANALYSIS_ALGORITHM
        or report.get("limitations") != list(_LIMITATIONS)
        or not isinstance(digest, str)
    ):
        return False
    expected = hashlib.sha256(_canonical_bytes(report)).hexdigest()
    return hmac.compare_digest(digest, expected)


def canonical_track_analysis_json(value: Mapping[str, Any]) -> str:
    """Serialise one local track-analysis report with stable public bytes."""
    return _canonical_bytes(value).decode()


__all__ = [
    "MAX_TRACK_DURATION_SECONDS",
    "MAX_TRACK_FILE_BYTES",
    "MAX_TRACK_SEAMS",
    "TRACK_ANALYSIS_ALGORITHM",
    "TRACK_ANALYSIS_SCHEMA",
    "TrackAnalysisLimits",
    "TrackAnalysisViolation",
    "analyse_track",
    "canonical_track_analysis_json",
    "verify_track_analysis_report",
]
