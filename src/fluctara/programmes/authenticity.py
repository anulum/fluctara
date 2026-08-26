# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Offline Programme Authenticity Verifier
"""Hash-bound programme references and bounded decoded-audio similarity.

An exact result is meaningful only when the reference came through an
authenticated FLUCTARA publication channel. A perceptual result is candidate
triage, never proof of authorship, integrity, purchase, or entitlement.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, cast

import numpy as np
import numpy.typing as npt

from fluctara.audio.quality import decode_wav
from fluctara.programmes.build import load_programme_candidate

AUDIO_FINGERPRINT_ALGORITHM = "fluctara-audio-fingerprint-v1"
AUTHENTICITY_SCHEMA = "fluctara.programme-authenticity-report.v1"
FINGERPRINT_SAMPLE_RATE_HZ = 8_000
FINGERPRINT_SEGMENTS = 32
FINGERPRINT_WINDOW_FRAMES = 2_048
FINGERPRINT_BANDS = 96
FINGERPRINT_FEATURES = FINGERPRINT_SEGMENTS * 2
PERCEPTUAL_MATCH_THRESHOLD = 58 / FINGERPRINT_FEATURES
MAX_AUDIO_FILE_BYTES = 1_073_741_824
MAX_FINGERPRINT_DURATION_SECONDS = 7_200

_MIN_INPUT_RATE_HZ = 8_000
_MAX_INPUT_RATE_HZ = 384_000
_MIN_ACTIVE_FRAMES = FINGERPRINT_SAMPLE_RATE_HZ
_ACTIVE_PADDING_FRAMES = 320
_LIMITATIONS = (
    "Exact matching depends on a reference obtained through an authenticated publication channel.",
    "Perceptual similarity is candidate triage, not proof of authorship, integrity, "
    "purchase, or entitlement.",
    "The frozen threshold is calibrated only on the named synthetic v1 corpus, "
    "not a population FPR/FNR estimate.",
)
_REVOCATION_LIMITATIONS = (
    "Use only a revocation list obtained through an authenticated FLUCTARA publication channel.",
    "A self-hash detects list changes but does not establish issuer identity or "
    "publication authority.",
)

FloatArray = npt.NDArray[np.float64]


class AuthenticityViolation(ValueError):
    """An authenticity input or reference failed closed."""


class AuthenticityResult(StrEnum):
    """Closed public result vocabulary."""

    EXACT_CANDIDATE_MATCH = "exact_candidate_match"
    PERCEPTUAL_CANDIDATE = "perceptual_candidate"
    NO_MATCH = "no_match"
    INACTIVE_REFERENCE = "inactive_reference"


def _canonical_bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _seal(value: dict[str, Any]) -> dict[str, Any]:
    sealed = cast(dict[str, Any], json.loads(_canonical_bytes(value)))
    sealed["report_sha256"] = hashlib.sha256(_canonical_bytes(sealed)).hexdigest()
    return sealed


def _read_audio(path: Path) -> bytes:
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise AuthenticityViolation("audio file is missing") from exc
    if path.is_symlink() or not resolved.is_file():
        raise AuthenticityViolation("audio input must be a regular non-symlink file")
    size = resolved.stat().st_size
    if size <= 0 or size > MAX_AUDIO_FILE_BYTES:
        raise AuthenticityViolation("audio input is empty or exceeds one GiB")
    try:
        return resolved.read_bytes()
    except OSError as exc:
        raise AuthenticityViolation("audio input is unreadable") from exc


def _mono_wav(wav_bytes: bytes) -> tuple[FloatArray, int]:
    try:
        channels, metadata = decode_wav(wav_bytes)
    except (TypeError, ValueError) as exc:
        raise AuthenticityViolation(
            "audio must be supported PCM16, PCM24, or float32 WAVE"
        ) from exc
    mono = np.asarray(np.mean(channels, axis=1, dtype=np.float64), dtype=np.float64)
    return mono, metadata["sample_rate"]


def _validate_pcm(samples: Sequence[float] | FloatArray, sample_rate_hz: int) -> FloatArray:
    values = np.asarray(samples, dtype=np.float64)
    if values.ndim != 1:
        raise AuthenticityViolation("decoded PCM must be one-dimensional")
    if not _MIN_INPUT_RATE_HZ <= sample_rate_hz <= _MAX_INPUT_RATE_HZ:
        raise AuthenticityViolation("sample_rate_hz must be in 8000..=384000")
    maximum = sample_rate_hz * MAX_FINGERPRINT_DURATION_SECONDS
    if values.size == 0 or values.size > maximum:
        raise AuthenticityViolation("decoded PCM duration is empty or exceeds two hours")
    if not np.all(np.isfinite(values)) or np.any(np.abs(values) > 1.0):
        raise AuthenticityViolation("decoded PCM samples must be finite and in [-1, 1]")
    return values


def _resample(samples: FloatArray, sample_rate_hz: int) -> FloatArray:
    target_length = (
        samples.size * FINGERPRINT_SAMPLE_RATE_HZ + sample_rate_hz // 2
    ) // sample_rate_hz
    positions = (
        np.arange(target_length, dtype=np.float64) * sample_rate_hz / FINGERPRINT_SAMPLE_RATE_HZ
    )
    return np.interp(positions, np.arange(samples.size, dtype=np.float64), samples)


def _active_signal(samples: FloatArray) -> FloatArray:
    centred = samples - np.mean(samples)
    peak = float(np.max(np.abs(centred)))
    if peak <= 1.0e-12:
        raise AuthenticityViolation("decoded PCM has no measurable active signal")
    active_indices = np.flatnonzero(np.abs(centred) >= peak * 0.01)
    start = max(0, int(active_indices[0]) - _ACTIVE_PADDING_FRAMES)
    end = min(centred.size, int(active_indices[-1]) + _ACTIVE_PADDING_FRAMES + 1)
    active = centred[start:end] / peak
    if active.size < _MIN_ACTIVE_FRAMES:
        raise AuthenticityViolation("decoded PCM needs at least one active second")
    return active


def _spectral_basis() -> tuple[FloatArray, FloatArray]:
    indices = np.arange(FINGERPRINT_WINDOW_FRAMES, dtype=np.float64)
    hann = 0.5 - 0.5 * np.cos(2.0 * np.pi * indices / (FINGERPRINT_WINDOW_FRAMES - 1))
    frequencies = 60.0 * np.power(
        3_800.0 / 60.0,
        np.arange(FINGERPRINT_BANDS, dtype=np.float64) / (FINGERPRINT_BANDS - 1),
    )
    angles = 2.0 * np.pi * frequencies[:, None] * indices / FINGERPRINT_SAMPLE_RATE_HZ
    return np.cos(angles) * hann, np.sin(angles) * hann


def audio_fingerprint(
    samples: Sequence[float] | FloatArray,
    sample_rate_hz: int,
) -> str:
    """Return a deterministic 512-bit similarity signature for decoded mono PCM."""

    active = _active_signal(_resample(_validate_pcm(samples, sample_rate_hz), sample_rate_hz))
    cosine, sine = _spectral_basis()
    span = active.size - FINGERPRINT_WINDOW_FRAMES
    signature = bytearray()
    for anchor in range(FINGERPRINT_SEGMENTS):
        start = (anchor * span + (FINGERPRINT_SEGMENTS - 1) // 2) // (FINGERPRINT_SEGMENTS - 1)
        window = active[start : start + FINGERPRINT_WINDOW_FRAMES]
        power = np.square(cosine @ window) + np.square(sine @ window)
        ordered = np.lexsort((-np.arange(FINGERPRINT_BANDS), -power))[:2]
        signature.extend(int(index) for index in ordered)
    return signature.hex()


def _decode_fingerprint(value: str) -> bytes:
    if len(value) != FINGERPRINT_FEATURES * 2 or any(
        character not in "0123456789abcdef" for character in value
    ):
        raise AuthenticityViolation("fingerprint must contain 128 lowercase hexadecimal characters")
    decoded = bytes.fromhex(value)
    if any(
        left >= FINGERPRINT_BANDS or right >= FINGERPRINT_BANDS or left == right
        for left, right in zip(decoded[::2], decoded[1::2], strict=True)
    ):
        raise AuthenticityViolation("fingerprint contains an invalid band pair")
    return decoded


def fingerprint_similarity(left: str, right: str) -> float:
    """Return the fraction of unordered retained band features shared per anchor."""

    first = _decode_fingerprint(left)
    second = _decode_fingerprint(right)
    matched = 0
    for offset in range(0, FINGERPRINT_FEATURES, 2):
        first_pair = first[offset : offset + 2]
        second_pair = second[offset : offset + 2]
        direct = int(first_pair[0] == second_pair[0]) + int(first_pair[1] == second_pair[1])
        crossed = int(first_pair[0] == second_pair[1]) + int(first_pair[1] == second_pair[0])
        matched += max(direct, crossed)
    return matched / FINGERPRINT_FEATURES


def issue_authenticity_reference(candidate_dir: Path, asset_id: str) -> dict[str, Any]:
    """Validate a candidate and issue a deterministic, self-hashed public reference."""

    manifest = load_programme_candidate(candidate_dir)
    matches = [asset for asset in manifest.passport.assets if asset.asset_id == asset_id]
    if len(matches) != 1 or not matches[0].media_type.startswith("audio/"):
        raise AuthenticityViolation("asset_id must select exactly one audio asset")
    asset = matches[0]
    candidate = candidate_dir.resolve(strict=True)
    audio = _read_audio(candidate / asset.filename)
    mono, sample_rate_hz = _mono_wav(audio)
    reference = {
        "schema_id": AUTHENTICITY_SCHEMA,
        "record_type": "reference",
        "algorithm": AUDIO_FINGERPRINT_ALGORITHM,
        "programme_id": manifest.passport.programme_id,
        "programme_version": manifest.passport.programme_version,
        "lifecycle": manifest.passport.lifecycle,
        "asset_id": asset.asset_id,
        "asset_sha256": asset.artifact_sha256,
        "passport_sha256": manifest.passport.passport_sha256,
        "build_manifest_sha256": manifest.build_manifest_sha256,
        "fingerprint": audio_fingerprint(mono, sample_rate_hz),
        "threshold": PERCEPTUAL_MATCH_THRESHOLD,
        "calibration_corpus": "tests/fixtures/programme_fingerprint_v1.json",
        "limitations": _LIMITATIONS,
    }
    return _seal(reference)


def load_authenticity_reference(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the closed public reference shape and its self-hash."""

    required = {
        "schema_id",
        "record_type",
        "algorithm",
        "programme_id",
        "programme_version",
        "lifecycle",
        "asset_id",
        "asset_sha256",
        "passport_sha256",
        "build_manifest_sha256",
        "fingerprint",
        "threshold",
        "calibration_corpus",
        "limitations",
        "report_sha256",
    }
    reference = dict(value)
    if set(reference) != required:
        raise AuthenticityViolation("authenticity reference fields are incomplete or unexpected")
    digest = reference.pop("report_sha256")
    expected = hashlib.sha256(_canonical_bytes(reference)).hexdigest()
    identifiers = ("asset_sha256", "passport_sha256", "build_manifest_sha256")
    public_identifiers = ("programme_id", "programme_version", "asset_id")
    if (
        reference["schema_id"] != AUTHENTICITY_SCHEMA
        or reference["record_type"] != "reference"
        or reference["algorithm"] != AUDIO_FINGERPRINT_ALGORITHM
        or reference["threshold"] != PERCEPTUAL_MATCH_THRESHOLD
        or reference["calibration_corpus"] != "tests/fixtures/programme_fingerprint_v1.json"
        or reference["lifecycle"] not in {"draft", "active", "withdrawn", "superseded"}
        or reference["limitations"] != list(_LIMITATIONS)
        or any(
            not isinstance(reference[name], str)
            or not reference[name]
            or len(reference[name]) > 128
            for name in public_identifiers
        )
        or any(
            not isinstance(reference[name], str)
            or len(reference[name]) != 64
            or any(character not in "0123456789abcdef" for character in reference[name])
            for name in identifiers
        )
        or not isinstance(digest, str)
        or not isinstance(reference["fingerprint"], str)
        or digest != expected
    ):
        raise AuthenticityViolation("authenticity reference metadata or digest is invalid")
    _decode_fingerprint(reference["fingerprint"])
    reference["report_sha256"] = digest
    return reference


def load_authenticity_revocations(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one externally authorised, self-hashed revocation list."""

    required = {
        "schema_id",
        "record_type",
        "revision",
        "revoked_references",
        "limitations",
        "report_sha256",
    }
    revocations = dict(value)
    if set(revocations) != required:
        raise AuthenticityViolation("authenticity revocation fields are incomplete or unexpected")
    digest = revocations.pop("report_sha256")
    expected = hashlib.sha256(_canonical_bytes(revocations)).hexdigest()
    entries = revocations["revoked_references"]
    if (
        revocations["schema_id"] != AUTHENTICITY_SCHEMA
        or revocations["record_type"] != "revocation_list"
        or not isinstance(revocations["revision"], int)
        or isinstance(revocations["revision"], bool)
        or revocations["revision"] < 1
        or revocations["limitations"] != list(_REVOCATION_LIMITATIONS)
        or not isinstance(entries, list)
        or len(entries) > 100_000
        or not isinstance(digest, str)
        or digest != expected
    ):
        raise AuthenticityViolation("authenticity revocation metadata or digest is invalid")
    fingerprints: list[str] = []
    for entry in entries:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"reference_sha256", "disposition", "replacement_reference_sha256"}
            or not isinstance(entry.get("reference_sha256"), str)
            or len(entry["reference_sha256"]) != 64
            or any(character not in "0123456789abcdef" for character in entry["reference_sha256"])
            or entry["disposition"] not in {"withdrawn", "superseded", "corrected"}
            or (
                entry["replacement_reference_sha256"] is not None
                and (
                    not isinstance(entry["replacement_reference_sha256"], str)
                    or len(entry["replacement_reference_sha256"]) != 64
                    or any(
                        character not in "0123456789abcdef"
                        for character in entry["replacement_reference_sha256"]
                    )
                )
            )
        ):
            raise AuthenticityViolation("authenticity revocation entry is invalid")
        fingerprints.append(entry["reference_sha256"])
    if fingerprints != sorted(set(fingerprints)):
        raise AuthenticityViolation("authenticity revocations must be unique and sorted")
    revocations["report_sha256"] = digest
    return revocations


def verify_programme_audio(
    reference: Mapping[str, Any],
    audio_path: Path,
    revocations: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Verify one local WAVE against a validated public programme reference."""

    expected = load_authenticity_reference(reference)
    revocation_list = None if revocations is None else load_authenticity_revocations(revocations)
    revocation_entry = None
    if revocation_list is not None:
        revocation_entry = next(
            (
                entry
                for entry in revocation_list["revoked_references"]
                if entry["reference_sha256"] == expected["report_sha256"]
            ),
            None,
        )
    observed = _read_audio(audio_path)
    observed_sha256 = hashlib.sha256(observed).hexdigest()
    exact = observed_sha256 == expected["asset_sha256"]
    similarity: float | None = None
    observed_fingerprint: str | None = None
    if not exact:
        mono, sample_rate_hz = _mono_wav(observed)
        observed_fingerprint = audio_fingerprint(mono, sample_rate_hz)
        similarity = fingerprint_similarity(
            cast(str, expected["fingerprint"]), observed_fingerprint
        )
    if expected["lifecycle"] != "active" or revocation_entry is not None:
        result = AuthenticityResult.INACTIVE_REFERENCE
    elif exact:
        result = AuthenticityResult.EXACT_CANDIDATE_MATCH
    elif cast(float, similarity) >= PERCEPTUAL_MATCH_THRESHOLD:
        result = AuthenticityResult.PERCEPTUAL_CANDIDATE
    else:
        result = AuthenticityResult.NO_MATCH
    report = {
        "schema_id": AUTHENTICITY_SCHEMA,
        "record_type": "verification",
        "reference_sha256": expected["report_sha256"],
        "revocation_list_sha256": (
            None if revocation_list is None else revocation_list["report_sha256"]
        ),
        "revocation_disposition": (
            None if revocation_entry is None else revocation_entry["disposition"]
        ),
        "replacement_reference_sha256": (
            None if revocation_entry is None else revocation_entry["replacement_reference_sha256"]
        ),
        "programme_id": expected["programme_id"],
        "programme_version": expected["programme_version"],
        "lifecycle": expected["lifecycle"],
        "asset_id": expected["asset_id"],
        "expected_asset_sha256": expected["asset_sha256"],
        "observed_asset_sha256": observed_sha256,
        "cryptographic_match": exact,
        "algorithm": AUDIO_FINGERPRINT_ALGORITHM,
        "observed_fingerprint": observed_fingerprint,
        "perceptual_similarity": similarity,
        "threshold": PERCEPTUAL_MATCH_THRESHOLD,
        "result": result,
        "limitations": _LIMITATIONS,
    }
    return _seal(report)


def canonical_authenticity_json(value: Mapping[str, Any]) -> str:
    """Serialize one authenticity record with stable public bytes."""

    return _canonical_bytes(value).decode()


__all__ = [
    "AUDIO_FINGERPRINT_ALGORITHM",
    "AUTHENTICITY_SCHEMA",
    "PERCEPTUAL_MATCH_THRESHOLD",
    "AuthenticityResult",
    "AuthenticityViolation",
    "audio_fingerprint",
    "canonical_authenticity_json",
    "fingerprint_similarity",
    "issue_authenticity_reference",
    "load_authenticity_reference",
    "load_authenticity_revocations",
    "verify_programme_audio",
]
