# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Local Track Analysis Tests
"""Real-file tests for the bounded local track-analysis public surface."""

from __future__ import annotations

import json
import os
import struct
import wave
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from jsonschema import Draft202012Validator  # type: ignore[import-untyped]  # no type data

from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.audio.track_analysis import (
    MAX_TRACK_DURATION_SECONDS,
    MAX_TRACK_FILE_BYTES,
    MAX_TRACK_SEAMS,
    TRACK_ANALYSIS_ALGORITHM,
    TRACK_ANALYSIS_SCHEMA,
    TrackAnalysisLimits,
    TrackAnalysisViolation,
    analyse_track,
    canonical_track_analysis_json,
    verify_track_analysis_report,
)
from fluctara.programmes.authenticity import issue_authenticity_reference
from fluctara.programmes.build import build_programme_candidate
from tests.fixtures.programme_build_test_support import create_programme_build_fixture

ROOT = Path(__file__).parents[2]
SCHEMA_PATH = ROOT / "schemas/fluctara.track-analysis-report.v1.schema.json"


def _signal(seconds: float = 2.0, sample_rate_hz: int = 48_000) -> np.ndarray:
    time = np.arange(round(seconds * sample_rate_hz), dtype=np.float64) / sample_rate_hz
    return 0.18 * np.sin(2.0 * np.pi * 220.0 * time) + 0.03


def _write_track(
    path: Path,
    *,
    seconds: float = 2.0,
    sample_rate_hz: int = 48_000,
    bit_depth: int = 16,
    mono: bool = False,
) -> Path:
    signal = _signal(seconds, sample_rate_hz).astype(np.float32)
    if mono:
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(sample_rate_hz)
            output.writeframes((signal * 32_767).astype("<i2").tobytes())
    else:
        path.write_bytes(stereo_to_wav_bytes(signal, signal * 0.8, sample_rate_hz, bit_depth))
    return path


def _write_channels(path: Path, channels: int, sample_rate_hz: int = 48_000) -> Path:
    frames = (np.zeros(sample_rate_hz, dtype="<i2").tobytes()) * channels
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(2)
        output.setframerate(sample_rate_hz)
        output.writeframes(frames)
    return path


def _write_empty_wave(path: Path) -> Path:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(48_000)
    return path


def _write_nonfinite_float_wave(path: Path) -> Path:
    payload = struct.pack("<ff", float("nan"), 0.0)
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + len(payload))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 3, 1, 48_000, 192_000, 4, 32)
        + b"data"
        + struct.pack("<I", len(payload))
    )
    path.write_bytes(header + payload)
    return path


def test_public_report_is_deterministic_schema_valid_and_path_free(tmp_path: Path) -> None:
    track = _write_track(tmp_path / "private-name.wav")
    first = analyse_track(track, seam_frames=[48_000])
    second = analyse_track(track, seam_frames=[48_000])

    assert first == second
    assert first["schema_id"] == TRACK_ANALYSIS_SCHEMA
    assert first["algorithm"] == TRACK_ANALYSIS_ALGORITHM
    assert first["source"]["encoding"] == "pcm_s16le"
    assert first["source"]["channels"] == 2
    assert first["source"]["duration_s"] == 2.0
    assert first["metrics"]["integrated_lufs"] is not None
    assert first["metrics"]["channel_observations"][0]["dc_offset"] > 0.0
    assert len(first["metrics"]["channel_pair_observations"]) == 1
    assert first["metrics"]["spectral"]["centroid_hz"] > 0.0
    assert first["metrics"]["seams"][0][0]["boundary_frame"] == 48_000
    assert first["programme_comparison"] is None
    assert first["privacy"]["network_requests"] == 0
    assert first["privacy"]["input_retention"] == "none_after_return"
    assert verify_track_analysis_report(first)
    encoded = canonical_track_analysis_json(first)
    assert "private-name.wav" not in encoded
    assert str(tmp_path) not in encoded
    Draft202012Validator(json.loads(SCHEMA_PATH.read_text())).validate(first)


@pytest.mark.parametrize(
    ("bit_depth", "mono", "encoding"),
    [(16, True, "pcm_s16le"), (24, False, "pcm_s24le"), (32, False, "ieee_float32le")],
)
def test_supported_encodings_use_the_real_quality_kernel(
    tmp_path: Path, bit_depth: int, mono: bool, encoding: str
) -> None:
    report = analyse_track(
        _write_track(tmp_path / f"track-{bit_depth}.wav", bit_depth=bit_depth, mono=mono)
    )
    assert report["source"]["encoding"] == encoding
    assert report["source"]["channels"] == (1 if mono else 2)
    assert report["metrics"]["quality_algorithm"] == "fluctara-aqk-bs1770-5-v1"
    Draft202012Validator(json.loads(SCHEMA_PATH.read_text())).validate(report)


@pytest.mark.parametrize(
    ("limits", "message"),
    [
        (TrackAnalysisLimits(max_file_bytes=True), "max_file_bytes"),
        (TrackAnalysisLimits(max_file_bytes=43), "max_file_bytes"),
        (TrackAnalysisLimits(max_file_bytes=MAX_TRACK_FILE_BYTES + 1), "max_file_bytes"),
        (TrackAnalysisLimits(max_duration_seconds=True), "max_duration_seconds"),
        (TrackAnalysisLimits(max_duration_seconds=0), "max_duration_seconds"),
        (
            TrackAnalysisLimits(max_duration_seconds=MAX_TRACK_DURATION_SECONDS + 1),
            "max_duration_seconds",
        ),
        (TrackAnalysisLimits(max_seam_frames=True), "max_seam_frames"),
        (TrackAnalysisLimits(max_seam_frames=-1), "max_seam_frames"),
        (TrackAnalysisLimits(max_seam_frames=MAX_TRACK_SEAMS + 1), "max_seam_frames"),
    ],
)
def test_public_limits_cannot_weaken_module_caps(
    tmp_path: Path, limits: TrackAnalysisLimits, message: str
) -> None:
    track = _write_track(tmp_path / "bounded.wav")
    with pytest.raises(TrackAnalysisViolation, match=message):
        analyse_track(track, limits=limits)


def test_regular_file_and_size_boundaries_fail_closed(tmp_path: Path) -> None:
    missing = tmp_path / "missing.wav"
    with pytest.raises(TrackAnalysisViolation, match="cannot be opened"):
        analyse_track(missing)

    target = _write_track(tmp_path / "target.wav")
    symlink = tmp_path / "link.wav"
    symlink.symlink_to(target)
    with pytest.raises(TrackAnalysisViolation, match="cannot be opened"):
        analyse_track(symlink)

    with pytest.raises(TrackAnalysisViolation, match="regular local file"):
        analyse_track(tmp_path)

    empty = tmp_path / "empty.wav"
    empty.touch()
    with pytest.raises(TrackAnalysisViolation, match="empty or exceeds"):
        analyse_track(empty)

    with pytest.raises(TrackAnalysisViolation, match="empty or exceeds"):
        analyse_track(target, limits=TrackAnalysisLimits(max_file_bytes=44))


@pytest.mark.parametrize(
    ("seams", "limits", "message"),
    [
        ([2, 3], TrackAnalysisLimits(max_seam_frames=1), "count exceeds"),
        ([True], TrackAnalysisLimits(), "must be integers"),
        ([3, 2], TrackAnalysisLimits(), "unique and increasing"),
        ([2, 2], TrackAnalysisLimits(), "unique and increasing"),
    ],
)
def test_seam_contract_rejects_ambiguous_requests(
    tmp_path: Path, seams: list[int], limits: TrackAnalysisLimits, message: str
) -> None:
    track = _write_track(tmp_path / "seams.wav")
    with pytest.raises(TrackAnalysisViolation, match=message):
        analyse_track(track, seam_frames=seams, limits=limits)


def test_media_adversaries_and_duration_fail_closed(tmp_path: Path) -> None:
    malformed = tmp_path / "malformed.wav"
    malformed.write_bytes(b"not a wave")
    with pytest.raises(TrackAnalysisViolation, match="supported PCM16"):
        analyse_track(malformed)

    unsupported_rate = _write_track(tmp_path / "rate.wav", sample_rate_hz=7_999)
    with pytest.raises(TrackAnalysisViolation, match="sample rate"):
        analyse_track(unsupported_rate)

    three_channels = _write_channels(tmp_path / "three.wav", 3)
    with pytest.raises(TrackAnalysisViolation, match="one or two channels"):
        analyse_track(three_channels)

    empty_wave = _write_empty_wave(tmp_path / "empty-container.wav")
    with pytest.raises(TrackAnalysisViolation, match="empty or exceeds max_duration"):
        analyse_track(empty_wave)

    long_track = _write_track(tmp_path / "long.wav", seconds=2.0)
    with pytest.raises(TrackAnalysisViolation, match="empty or exceeds max_duration"):
        analyse_track(long_track, limits=TrackAnalysisLimits(max_duration_seconds=1))

    nonfinite = _write_nonfinite_float_wave(tmp_path / "nan.wav")
    with pytest.raises(TrackAnalysisViolation, match="decoded track or seam set"):
        analyse_track(nonfinite)

    valid = _write_track(tmp_path / "boundary.wav")
    with pytest.raises(TrackAnalysisViolation, match="decoded track or seam set"):
        analyse_track(valid, seam_frames=[1])


def test_optional_owned_reference_comparison_reuses_authenticity_contract(tmp_path: Path) -> None:
    fixture = create_programme_build_fixture(tmp_path / "candidate", audio_duration_seconds=2.0)
    candidate = build_programme_candidate(
        build_id="build.track-analysis.1",
        built_at=datetime(2026, 8, 26, tzinfo=UTC),
        passport=fixture.passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=fixture.release_root,
        gate_results=fixture.gates,
        output_root=fixture.output_root,
    )
    reference = issue_authenticity_reference(candidate, "asset.alpha-focus.master")
    report = analyse_track(candidate / "media/master.wav", reference=reference)
    assert report["programme_comparison"]["result"] == "exact_candidate_match"
    assert report["programme_comparison"]["cryptographic_match"] is True
    assert verify_track_analysis_report(report)
    Draft202012Validator(json.loads(SCHEMA_PATH.read_text())).validate(report)

    with pytest.raises(TrackAnalysisViolation, match="comparison failed closed"):
        analyse_track(candidate / "media/master.wav", reference={})
    with pytest.raises(TrackAnalysisViolation, match="revocations require"):
        analyse_track(candidate / "media/master.wav", revocations={})


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("schema_id", "unsupported"),
        ("record_type", "unsupported"),
        ("algorithm", "unsupported"),
        ("limitations", []),
        ("report_sha256", 1),
    ],
)
def test_report_verifier_rejects_tampering(tmp_path: Path, field: str, replacement: object) -> None:
    report = analyse_track(_write_track(tmp_path / "verify.wav"))
    report[field] = replacement
    assert verify_track_analysis_report(report) is False

    report = analyse_track(tmp_path / "verify.wav")
    report["source"]["file_bytes"] += 1
    assert verify_track_analysis_report(report) is False
    assert verify_track_analysis_report({}) is False


def test_canonical_json_rejects_nonfinite_values() -> None:
    with pytest.raises(ValueError, match="Out of range float"):
        canonical_track_analysis_json({"value": float("nan")})


def test_regular_file_mode_is_not_changed(tmp_path: Path) -> None:
    track = _write_track(tmp_path / "mode.wav")
    before = os.stat(track).st_mode
    analyse_track(track)
    assert os.stat(track).st_mode == before
