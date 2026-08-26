# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Authenticity Tests
"""Real-byte tests for the offline authenticity surface and frozen corpus."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

from fluctara.audio.quality import decode_wav
from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.programmes.authenticity import (
    MAX_AUDIO_FILE_BYTES,
    AuthenticityResult,
    AuthenticityViolation,
    audio_fingerprint,
    canonical_authenticity_json,
    fingerprint_similarity,
    issue_authenticity_reference,
    load_authenticity_reference,
    load_authenticity_revocations,
    verify_programme_audio,
)
from fluctara.programmes.build import build_programme_candidate
from tests.fixtures.programme_build_test_support import create_programme_build_fixture

ROOT = Path(__file__).parents[2]
CORPUS_PATH = ROOT / "tests/fixtures/programme_fingerprint_v1.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.programme-authenticity-report.v1.schema.json"
REVOCATION_LIMITATIONS = [
    "Use only a revocation list obtained through an authenticated FLUCTARA publication channel.",
    "A self-hash detects list changes but does not establish issuer identity or "
    "publication authority.",
]


FloatArray = npt.NDArray[np.float64]


def _signal(frequencies: list[float], sample_rate_hz: int = 48_000) -> FloatArray:
    time = np.arange(sample_rate_hz * 2, dtype=np.float64) / sample_rate_hz
    signal = np.zeros_like(time)
    for order, frequency in enumerate(frequencies):
        signal += 0.15 / (order + 1) * np.sin(2 * np.pi * frequency * time + order * 0.2)
    return signal


def _wav(samples: FloatArray, sample_rate_hz: int = 48_000) -> bytes:
    values = samples.astype(np.float32)
    return stereo_to_wav_bytes(values, values, sample_rate_hz, 16)


def _candidate(root: Path) -> tuple[Path, Path]:
    fixture = create_programme_build_fixture(root, audio_duration_seconds=2.0)
    candidate = build_programme_candidate(
        build_id="build.alpha-focus.1",
        built_at=datetime(2026, 8, 26, tzinfo=UTC),
        passport=fixture.passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=fixture.release_root,
        gate_results=fixture.gates,
        output_root=fixture.output_root,
    )
    return candidate, candidate / "media/master.wav"


def _reseal(reference: dict[str, object], **updates: object) -> dict[str, object]:
    value = {key: item for key, item in reference.items() if key != "report_sha256"}
    value.update(updates)
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    value["report_sha256"] = hashlib.sha256(encoded).hexdigest()
    return value


def _revocations(*entries: dict[str, object]) -> dict[str, object]:
    return _reseal(
        {
            "schema_id": "fluctara.programme-authenticity-report.v1",
            "record_type": "revocation_list",
            "revision": 1,
            "revoked_references": list(entries),
            "limitations": REVOCATION_LIMITATIONS,
        }
    )


def test_frozen_corpus_calibrates_threshold_without_false_results() -> None:
    corpus = json.loads(CORPUS_PATH.read_text())
    signals = [_signal(record["frequencies_hz"]) for record in corpus["canonical_signals"]]
    fingerprints = [audio_fingerprint(signal, 48_000) for signal in signals]
    assert fingerprints == [record["fingerprint"] for record in corpus["canonical_signals"]]

    unrelated = [
        round(fingerprint_similarity(fingerprints[left], fingerprints[right]) * 64)
        for left, right in combinations(range(4), 2)
    ]
    assert unrelated == corpus["unrelated_canonical_pairs"]["expected_feature_matches"]

    transformed_matches = []
    tampered_matches = []
    for index, (record, signal) in enumerate(
        zip(corpus["canonical_signals"], signals, strict=True)
    ):
        rng = np.random.default_rng(record["transcode_noise_seed"])
        transformed = np.clip(signal * 0.4 + rng.normal(0.0, 1.0e-5, signal.size), -1.0, 1.0)
        transformed = np.round(transformed * 32_767) / 32_767
        positions = np.arange(round(transformed.size * 44_100 / 48_000)) * 48_000 / 44_100
        resampled = np.interp(positions, np.arange(transformed.size), transformed)
        transformed_matches.append(
            round(
                fingerprint_similarity(fingerprints[index], audio_fingerprint(resampled, 44_100))
                * 64
            )
        )
        tampered = signal.copy()
        tampered[signal.size // 2 : 3 * signal.size // 4] = signals[(index + 1) % 4][
            signal.size // 2 : 3 * signal.size // 4
        ]
        tampered_matches.append(
            round(
                fingerprint_similarity(fingerprints[index], audio_fingerprint(tampered, 48_000))
                * 64
            )
        )
    assert transformed_matches == corpus["codec_like_transform"]["expected_feature_matches"]
    assert tampered_matches == corpus["local_substitution"]["expected_feature_matches"]

    adversarial = [
        round(
            fingerprint_similarity(
                fingerprints[0],
                audio_fingerprint(_signal([997 + delta, 1013 + delta, 220, 37]), 48_000),
            )
            * 64
        )
        for delta in corpus["near_tone_adversaries"][
            "frequency_offsets_hz_for_first_two_components"
        ]
    ]
    assert adversarial == corpus["near_tone_adversaries"]["expected_feature_matches"]
    assert corpus["calibration"] == {
        "positive_count": 4,
        "positive_minimum_feature_matches": 64,
        "negative_count": 14,
        "negative_maximum_feature_matches": 50,
        "midpoint_feature_matches": 57,
        "threshold_feature_matches": 58,
        "threshold": 0.90625,
        "observed_false_negatives": 0,
        "observed_false_positives": 0,
    }


@pytest.mark.parametrize(
    ("samples", "sample_rate_hz", "message"),
    [
        (np.zeros((2, 2)), 8_000, "one-dimensional"),
        (np.zeros(8_000), 7_999, "8000..=384000"),
        (np.zeros(8_000), 384_001, "8000..=384000"),
        (np.array([]), 8_000, "empty or exceeds"),
        (np.array([np.nan]), 8_000, "finite"),
        (np.array([1.1]), 8_000, "finite"),
        (np.zeros(8_000), 8_000, "no measurable"),
        (np.sin(np.arange(4_000)), 8_000, "one active second"),
    ],
)
def test_fingerprint_rejects_invalid_decoded_pcm(
    samples: FloatArray, sample_rate_hz: int, message: str
) -> None:
    with pytest.raises(AuthenticityViolation, match=message):
        audio_fingerprint(samples, sample_rate_hz)


def test_similarity_validates_signatures_and_unordered_pairs() -> None:
    reference = "0102" * 32
    assert fingerprint_similarity(reference, "0201" * 32) == 1.0
    assert fingerprint_similarity(reference, "0103" * 32) == 0.5
    for invalid in ("00", "GG" * 64, "60" * 64, "0101" * 32):
        with pytest.raises(AuthenticityViolation):
            fingerprint_similarity(reference, invalid)


def test_compiled_kernel_matches_python_public_surface() -> None:
    native = pytest.importorskip("fluctara_engine")
    signal = _signal([997.0, 1013.0, 220.0, 37.0])
    expected = audio_fingerprint(signal, 48_000)
    observed = native.py_audio_fingerprint(signal.tolist(), 48_000)
    assert observed == expected
    assert native.py_fingerprint_similarity(expected, observed) == 1.0
    with pytest.raises(ValueError, match="sample_rate_hz"):
        native.py_audio_fingerprint(signal.tolist(), 1)
    with pytest.raises(ValueError, match="128 hexadecimal"):
        native.py_fingerprint_similarity("00", "00")


def test_reference_and_verification_cover_exact_perceptual_no_match_and_revocation(
    tmp_path: Path,
) -> None:
    candidate, master = _candidate(tmp_path)
    reference = issue_authenticity_reference(candidate, "asset.alpha-focus.master")
    validated = load_authenticity_reference(reference)
    assert canonical_authenticity_json(reference) == canonical_authenticity_json(validated)

    schema = json.loads(SCHEMA_PATH.read_text())
    validator = Draft202012Validator(schema)
    validator.validate(reference)

    exact = verify_programme_audio(reference, master)
    assert exact["result"] == AuthenticityResult.EXACT_CANDIDATE_MATCH
    assert exact["cryptographic_match"] is True
    assert exact["observed_fingerprint"] is None
    validator.validate(exact)

    current_revocations = _revocations()
    exact_with_status = verify_programme_audio(reference, master, current_revocations)
    assert exact_with_status["result"] == AuthenticityResult.EXACT_CANDIDATE_MATCH
    assert exact_with_status["revocation_list_sha256"] == current_revocations["report_sha256"]
    validator.validate(current_revocations)
    validator.validate(exact_with_status)

    samples, metadata = decode_wav(master.read_bytes())
    codec_like = np.round(samples * 0.4 * 32_767) / 32_767
    codec_path = tmp_path / "codec-like.wav"
    codec_path.write_bytes(
        stereo_to_wav_bytes(
            codec_like[:, 0].astype(np.float32),
            codec_like[:, 1].astype(np.float32),
            metadata["sample_rate"],
            16,
        )
    )
    perceptual = verify_programme_audio(reference, codec_path)
    assert perceptual["result"] == AuthenticityResult.PERCEPTUAL_CANDIDATE
    assert perceptual["cryptographic_match"] is False
    assert perceptual["perceptual_similarity"] == 1.0
    validator.validate(perceptual)

    unrelated_path = tmp_path / "unrelated.wav"
    unrelated_path.write_bytes(_wav(_signal([440.0, 447.0, 90.0, 180.0])))
    unrelated = verify_programme_audio(reference, unrelated_path)
    assert unrelated["result"] == AuthenticityResult.NO_MATCH
    assert unrelated["perceptual_similarity"] == 0.0

    withdrawn = verify_programme_audio(_reseal(reference, lifecycle="withdrawn"), master)
    assert withdrawn["result"] == AuthenticityResult.INACTIVE_REFERENCE

    replacement = "f" * 64
    revoked = _revocations(
        {
            "reference_sha256": reference["report_sha256"],
            "disposition": "corrected",
            "replacement_reference_sha256": replacement,
        }
    )
    revoked_result = verify_programme_audio(reference, master, revoked)
    assert revoked_result["result"] == AuthenticityResult.INACTIVE_REFERENCE
    assert revoked_result["revocation_disposition"] == "corrected"
    assert revoked_result["replacement_reference_sha256"] == replacement
    validator.validate(revoked)
    validator.validate(revoked_result)


def test_reference_and_file_validation_fail_closed(tmp_path: Path) -> None:
    candidate, _ = _candidate(tmp_path / "candidate")
    with pytest.raises(AuthenticityViolation, match="exactly one audio"):
        issue_authenticity_reference(candidate, "missing")
    with pytest.raises(AuthenticityViolation, match="exactly one audio"):
        issue_authenticity_reference(candidate, "asset.alpha-focus.source")
    reference = issue_authenticity_reference(candidate, "asset.alpha-focus.master")

    bad_references = [
        {key: value for key, value in reference.items() if key != "asset_id"},
        _reseal(reference, algorithm="unknown"),
        _reseal(reference, programme_id=""),
        _reseal(reference, asset_sha256="z" * 64),
        _reseal(reference, fingerprint="00" * 64),
        _reseal(reference, fingerprint=1),
        {**reference, "report_sha256": "0" * 64},
    ]
    for invalid in bad_references:
        with pytest.raises(AuthenticityViolation):
            load_authenticity_reference(invalid)

    valid_revocation = _revocations(
        {
            "reference_sha256": "b" * 64,
            "disposition": "withdrawn",
            "replacement_reference_sha256": None,
        }
    )
    assert load_authenticity_revocations(valid_revocation) == valid_revocation
    bad_revocations = [
        {key: value for key, value in valid_revocation.items() if key != "revision"},
        _reseal(valid_revocation, revision=True),
        _revocations({"reference_sha256": "bad"}),
        _revocations(
            {
                "reference_sha256": "b" * 64,
                "disposition": "withdrawn",
                "replacement_reference_sha256": None,
            },
            {
                "reference_sha256": "a" * 64,
                "disposition": "superseded",
                "replacement_reference_sha256": "c" * 64,
            },
        ),
    ]
    for invalid in bad_revocations:
        with pytest.raises(AuthenticityViolation):
            load_authenticity_revocations(invalid)

    missing = tmp_path / "missing.wav"
    with pytest.raises(AuthenticityViolation, match="missing"):
        verify_programme_audio(reference, missing)
    directory = tmp_path / "directory"
    directory.mkdir()
    with pytest.raises(AuthenticityViolation, match="regular non-symlink"):
        verify_programme_audio(reference, directory)
    symlink = tmp_path / "link.wav"
    symlink.symlink_to(candidate / "media/master.wav")
    with pytest.raises(AuthenticityViolation, match="regular non-symlink"):
        verify_programme_audio(reference, symlink)
    empty = tmp_path / "empty.wav"
    empty.touch()
    with pytest.raises(AuthenticityViolation, match="empty or exceeds"):
        verify_programme_audio(reference, empty)
    huge = tmp_path / "huge.wav"
    with huge.open("wb") as handle:
        handle.seek(MAX_AUDIO_FILE_BYTES)
        handle.write(b"0")
    with pytest.raises(AuthenticityViolation, match="empty or exceeds"):
        verify_programme_audio(reference, huge)
    malformed = tmp_path / "malformed.wav"
    malformed.write_bytes(b"not wave")
    with pytest.raises(AuthenticityViolation, match="supported PCM16"):
        verify_programme_audio(reference, malformed)

    unreadable = tmp_path / "unreadable.wav"
    unreadable.write_bytes(b"bytes")
    unreadable.chmod(0)
    try:
        with pytest.raises(AuthenticityViolation, match="unreadable"):
            verify_programme_audio(reference, unreadable)
    finally:
        unreadable.chmod(0o600)
    assert os.path.getsize(huge) == MAX_AUDIO_FILE_BYTES + 1
