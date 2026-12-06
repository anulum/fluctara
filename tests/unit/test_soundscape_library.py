# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test governed soundscape packages
"""Behavioral tests for deterministic soundscape packaging and provenance."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import zipfile
from collections.abc import Callable
from typing import Any, Literal

import numpy as np
import pytest

from fluctara.audio.quality import AudioQualityViolation, decode_wav
from fluctara.audio.soundscape_library import (
    ACTIVE_SOURCE_VERSION,
    SoundscapePackageRequest,
    _passport_json,
    build_soundscape_package,
    encode_mono_wav,
    get_soundscape_source,
    list_soundscape_sources,
)
from fluctara.audio.synthesizer import AudioSynthesizer, ProceduralSoundscapeAssetParams


def _rust_digest(samples: np.ndarray[Any, np.dtype[np.float32]]) -> str:
    hasher = hashlib.sha256()
    hasher.update(struct.pack("<Q", samples.size))
    hasher.update(samples.astype("<f4").tobytes())
    return hasher.hexdigest()


def _fake_build(
    self: AudioSynthesizer,
    params: ProceduralSoundscapeAssetParams,
) -> tuple[np.ndarray[Any, np.dtype[np.float32]], dict[str, Any]]:
    frames = np.arange(params.frame_count, dtype=np.float64)
    samples = (0.1 * np.sin(2.0 * np.pi * 173.0 * frames / self.sample_rate)).astype(np.float32)
    source = get_soundscape_source(params.source_id, params.source_version)
    return samples, {
        "schema_version": "fluctara.soundscape-build-manifest.v1",
        "library_version": "2026.07.30",
        "source": {
            **source,
            "source_id": params.source_id,
            "version": params.source_version,
            "seed": source["seed"],
            "lifecycle": "active",
            "generator_algorithm": "fluctara-procedural-environment-v1",
            "provenance": {
                "source_class": "procedural_synthetic",
                "field_recording": False,
                "third_party_assets": False,
            },
            "safety": {
                "sudden_thunder": False,
                "alarms": False,
                "voices": False,
                "wildlife_distress": False,
                "startling_events": False,
            },
        },
        "source_pcm_sha256": _rust_digest(samples),
        "sample_rate_hz": self.sample_rate,
        "start_frame": params.start_frame,
        "frame_count": params.frame_count,
        "passed": True,
        "violations": [],
        "manifest_sha256": "a" * 64,
    }


def test_catalogue_is_truthful_and_does_not_follow_withdrawal_silently() -> None:
    active = list_soundscape_sources()
    history = list_soundscape_sources(include_withdrawn=True)
    assert len(active) == 7
    assert len(history) == 8
    assert {source["kind"] for source in active} == {
        "rain",
        "forest",
        "stream",
        "ocean",
        "wind",
        "fire",
        "night",
    }
    assert all(
        source["source_class"] == "procedural_synthetic"
        and source["field_recording"] is False
        and source["third_party_assets"] is False
        and source["capture_location"] is None
        and source["microphone"] is None
        for source in history
    )
    withdrawn = get_soundscape_source("procedural-gentle-rain", "0.9.0")
    assert withdrawn["lifecycle"] == "withdrawn"
    assert withdrawn["superseded_by"] == ACTIVE_SOURCE_VERSION
    with pytest.raises(KeyError, match="not found"):
        get_soundscape_source("procedural-gentle-rain", "latest")


def test_package_is_deterministic_and_hash_binds_every_variant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AudioSynthesizer, "procedural_soundscape_asset", _fake_build)
    request = SoundscapePackageRequest(
        source_id="procedural-gentle-rain",
        sample_rate_hz=8_000,
        frame_count=8_000,
    )
    first = build_soundscape_package(request)
    second = build_soundscape_package(request)
    assert first.archive == second.archive
    assert first.passport == second.passport
    assert first.archive_sha256 == hashlib.sha256(first.archive).hexdigest()
    assert first.passport["quality_report"]["passed"] is True
    assert first.passport["carrier_integrity"]["status"] == "not_assessed_standalone_asset"
    assert len(first.passport["codec_variants"]) == 3
    passport_core = dict(first.passport)
    passport_digest = passport_core.pop("passport_sha256")
    # Use the library's own passport encoding rather than restating it here: a
    # test that reimplements the serialisation stops testing the contract and
    # starts testing its own copy, which is how the float-precision difference
    # between the two encoders went unnoticed.
    assert passport_digest == hashlib.sha256(_passport_json(passport_core)).hexdigest()
    with zipfile.ZipFile(io.BytesIO(first.archive)) as archive:
        assert set(archive.namelist()) == {
            "procedural-gentle-rain-1.0.0-16bit.wav",
            "procedural-gentle-rain-1.0.0-24bit.wav",
            "procedural-gentle-rain-1.0.0-32bit.wav",
            "soundscape_passport.json",
        }
        assert json.loads(archive.read("soundscape_passport.json")) == first.passport
        for file_record in first.passport["files"]:
            payload = archive.read(file_record["name"])
            assert hashlib.sha256(payload).hexdigest() == file_record["sha256"]
            assert len(payload) == file_record["size_bytes"]


def test_programme_package_requires_exact_verified_carrier_receipt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fluctara_engine = pytest.importorskip("fluctara_engine")

    monkeypatch.setattr(AudioSynthesizer, "procedural_soundscape_asset", _fake_build)
    monkeypatch.setattr(fluctara_engine, "py_verify_environmental_mix_receipt", lambda value: True)
    request = SoundscapePackageRequest(
        source_id="procedural-gentle-stream",
        sample_rate_hz=8_000,
        frame_count=8_000,
        purpose="programme_mix",
    )
    samples, manifest = _fake_build(
        AudioSynthesizer(8_000),
        ProceduralSoundscapeAssetParams(
            source_id=request.source_id,
            frame_count=request.frame_count,
        ),
    )
    del samples
    source = manifest["source"]
    receipt = {
        "schema_version": "fluctara.environmental_mix_receipt.v1",
        "passed": True,
        "violations": [],
        "receipt_sha256": "b" * 64,
        "source": {
            "source_id": request.source_id,
            "source_version": source["generator_algorithm"],
            "seed": source["seed"],
        },
        "current_source_sha256": manifest["source_pcm_sha256"],
    }
    package = build_soundscape_package(request, environmental_mix_receipt=receipt)
    assert (
        package.passport["carrier_integrity"]["status"]
        == "verified_objective_signal_preservation_only"
    )
    mismatched = receipt | {"current_source_sha256": "0" * 64}
    with pytest.raises(AudioQualityViolation, match="does not bind"):
        build_soundscape_package(request, environmental_mix_receipt=mismatched)


def test_withdrawn_unsafe_and_oversized_requests_fail_before_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AudioSynthesizer, "procedural_soundscape_asset", _fake_build)
    with pytest.raises(ValueError, match="withdrawn"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                source_version="0.9.0",
            )
        )
    with pytest.raises(ValueError, match="2,000,000"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                frame_count=2_000_001,
            )
        )
    with pytest.raises(ValueError, match="sample_rate_hz"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                sample_rate_hz=7_999,
            )
        )
    with pytest.raises(ValueError, match="start_frame"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                start_frame=-1,
            )
        )
    with pytest.raises(ValueError, match="approved use window"):
        build_soundscape_package(
            SoundscapePackageRequest(
                source_id="procedural-gentle-rain",
                sample_rate_hz=8_000,
                start_frame=14_400_000,
                frame_count=1,
            )
        )

    def unsafe_build(
        self: AudioSynthesizer,
        params: ProceduralSoundscapeAssetParams,
    ) -> tuple[np.ndarray[Any, np.dtype[np.float32]], dict[str, Any]]:
        samples, manifest = _fake_build(self, params)
        manifest["source"]["safety"]["voices"] = True
        return samples, manifest

    monkeypatch.setattr(AudioSynthesizer, "procedural_soundscape_asset", unsafe_build)
    with pytest.raises(RuntimeError, match="evidence mismatch"):
        build_soundscape_package(SoundscapePackageRequest(source_id="procedural-gentle-rain"))


def test_identifiers_and_carrier_receipt_parser_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(AudioSynthesizer, "procedural_soundscape_asset", _fake_build)
    with pytest.raises(ValueError, match="invalid source_id"):
        get_soundscape_source("../rain", ACTIVE_SOURCE_VERSION)
    with pytest.raises(ValueError, match="invalid source_version"):
        get_soundscape_source("procedural-gentle-rain", "../1")
    standalone = SoundscapePackageRequest(source_id="procedural-gentle-rain")
    with pytest.raises(ValueError, match="must not attach"):
        build_soundscape_package(standalone, environmental_mix_receipt={"passed": True})
    programme = SoundscapePackageRequest(
        source_id="procedural-gentle-rain",
        purpose="programme_mix",
    )
    with pytest.raises(ValueError, match="requires"):
        build_soundscape_package(programme)
    with pytest.raises(ValueError, match="65,536"):
        build_soundscape_package(
            programme,
            environmental_mix_receipt={"padding": "x" * 65_537},
        )


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_mono_wave_variants_round_trip_with_parser_bounds(
    bit_depth: Literal[16, 24, 32],
) -> None:
    samples = np.linspace(-0.5, 0.5, 257, dtype=np.float32)
    wav = encode_mono_wav(samples, 48_000, bit_depth)
    decoded, fmt = decode_wav(wav)
    assert decoded.shape == (257, 1)
    assert fmt == {
        "audio_format": 3 if bit_depth == 32 else 1,
        "channels": 1,
        "sample_rate": 48_000,
        "bit_depth": bit_depth,
    }
    with pytest.raises(ValueError, match="bounded mono"):
        encode_mono_wav(np.zeros((2, 2), dtype=np.float32), 48_000, 16)
    with pytest.raises(ValueError, match="finite"):
        encode_mono_wav(np.array([np.nan], dtype=np.float32), 48_000, 16)
    with pytest.raises(ValueError, match="sample_rate_hz"):
        encode_mono_wav(samples, 7_999, 16)
    # A 64-bit depth breaks the typed signature on purpose, so the encoder is called untyped.
    encode_untyped: Callable[..., object] = encode_mono_wav
    with pytest.raises(ValueError, match="bit_depth"):
        encode_untyped(samples, 48_000, 64)
