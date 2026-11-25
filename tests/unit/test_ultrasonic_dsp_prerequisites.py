# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — High-Rate EBU, Per-Channel Spectral & Lossless Subcarrier Tests
"""Real-surface tests for high-sample-rate EBU Mode / loudness normalisation,
per-channel and mid/side spectral observations, and lossless container guards
for tracks declaring high-frequency control subcarriers.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from fluctara.audio.conformance import (
    measure_ebu_mode,
    true_peak_linear,
    two_phase_true_peak_estimate,
)
from fluctara.audio.functional_carriers import (
    DEFAULT_CEILING_DBTP,
    DEFAULT_TARGET_LUFS,
    normalise_lufs_dbtp,
)
from fluctara.audio.quality import QualityConfig, analyze_pcm, require_quality
from fluctara.contracts.studio_export import (
    StudioExportManifest,
    declares_high_frequency_subcarrier,
    validate_subcarrier_export_container,
)
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.studio.export_codec import StudioExportRenderError, validate_codec_for_subcarrier


def _stereo_sine(
    sample_rate_hz: int,
    frequency_hz: float,
    seconds: float,
    amplitude: float = 0.1,
    *,
    invert_right: bool = False,
) -> np.ndarray:
    frames = round(sample_rate_hz * seconds)
    t = np.arange(frames, dtype=np.float64) / float(sample_rate_hz)
    left = amplitude * np.sin(2.0 * np.pi * frequency_hz * t)
    right = -left if invert_right else left.copy()
    return np.column_stack((left, right))


def _project_manifest_payload(
    *,
    sample_rate_hz: int,
    export_format: str,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    duration_s = float(parameters.get("duration_s", 0.1))
    content = StudioProjectContent.model_validate(
        {
            "title": "High-frequency control study",
            "settings": {
                "generator": "binaural",
                "parameters": {
                    "sample_rate": sample_rate_hz,
                    "duration_s": duration_s,
                    **parameters,
                },
            },
        }
    )
    return {
        "project_id": "studio-" + "a" * 32,
        "revision": 1,
        "portable": portable_studio_document(content).model_dump(mode="json"),
        "settings": {"format": export_format, "bit_depth": 24, "cycles": 1},
        "renderer": {
            "source_sha256": "c" * 64,
            "dependency_sha256": "d" * 64,
            "toolchain": {"python": "3.12.15"},
        },
        "sample_rate_hz": sample_rate_hz,
        "frame_count": max(1, int(sample_rate_hz * duration_s)),
    }


def test_high_sample_rate_ebu_mode_and_true_peak_match_declared_profiles() -> None:
    """EBU Mode and true-peak support 88.2/96/192 kHz and reject malformed/unsupported inputs."""
    amp = 10.0 ** (-20.0 / 20.0)
    for rate in (88_200, 96_000, 192_000):
        stereo = _stereo_sine(rate, 1_000.0, 1.0, amplitude=amp)
        ebu = measure_ebu_mode(stereo, rate)
        assert ebu.sample_rate_hz == rate
        assert ebu.integrated_lufs == pytest.approx(-20.0, abs=0.15)
        assert ebu.maximum_true_peak_dbtp == pytest.approx(-20.0, abs=0.1)

        # 10 kHz high-shelf boost stays within 0.05 LU across high sample rates.
        shelf = measure_ebu_mode(_stereo_sine(rate, 10_000.0, 1.0, amplitude=amp), rate)
        assert shelf.integrated_lufs == pytest.approx(-16.65, abs=0.15)

    # Half-sample 24 kHz peak in 96 kHz PCM: raw samples read -3.01 dBFS, 2x FIR recovers ~0 dBTP.
    n_frames = 4_096
    fade = 64
    idx = np.arange(n_frames, dtype=np.float64)
    env = np.ones(n_frames, dtype=np.float64)
    env[:fade] = 0.5 - 0.5 * np.cos(np.pi * idx[:fade] / fade)
    env[-fade:] = 0.5 - 0.5 * np.cos(np.pi * (n_frames - 1 - idx[-fade:]) / fade)
    wave = env * np.sin(2.0 * np.pi * 24_000.0 * idx / 96_000.0 + math.pi / 4.0)
    stereo_96k = np.column_stack((wave, wave))
    assert 20.0 * math.log10(float(np.max(np.abs(stereo_96k)))) < -2.9
    tp_db = 20.0 * math.log10(true_peak_linear(stereo_96k, 96_000))
    assert abs(tp_db) < 0.05

    # Validation edge paths on 2x and 1x (192 kHz) true-peak helpers.
    with pytest.raises(ValueError, match="frame-by-channel"):
        two_phase_true_peak_estimate(np.zeros(8, dtype=np.float64))
    bad_2x = np.zeros((8, 2), dtype=np.float64)
    bad_2x[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        two_phase_true_peak_estimate(bad_2x)
    with pytest.raises(ValueError, match="frame-by-channel"):
        true_peak_linear(np.zeros(8, dtype=np.float64), 192_000)
    with pytest.raises(ValueError, match="finite"):
        true_peak_linear(bad_2x, 192_000)


def test_normalise_lufs_dbtp_supports_high_sample_rates_on_python_fallback() -> None:
    """Linear stereo loudness normalisation works across 44.1/48/88.2/96/192 kHz."""
    for rate in (44_100, 48_000, 88_200, 96_000, 192_000):
        stereo = _stereo_sine(rate, 1_000.0, 0.6, amplitude=0.05)
        left = stereo[:, 0].astype(np.float32)
        right = stereo[:, 1].astype(np.float32)
        mastered = normalise_lufs_dbtp(
            left,
            right,
            sample_rate_hz=rate,
            target_lufs=DEFAULT_TARGET_LUFS,
            ceiling_dbtp=DEFAULT_CEILING_DBTP,
            use_native=False,
        )
        assert mastered.output_lufs == pytest.approx(DEFAULT_TARGET_LUFS, abs=0.1)
        assert mastered.output_true_peak_dbtp <= DEFAULT_CEILING_DBTP + 0.05

    with pytest.raises(ValueError, match="44100, 48000, 88200, 96000, or 192000 Hz"):
        normalise_lufs_dbtp(
            np.ones(128, dtype=np.float32) * 0.1,
            np.ones(128, dtype=np.float32) * 0.1,
            sample_rate_hz=32_000,
            use_native=False,
        )


def test_python_fallback_matches_conformance_and_native_within_micro_lu_at_44k_and_48k() -> None:
    """Python fallback BS.1770 high-pass numerator matches conformance/native within 1e-6 LU."""
    rng = np.random.default_rng(20261125)
    for rate in (44_100, 48_000):
        frames = rate * 2
        t = np.arange(frames, dtype=np.float64) / float(rate)
        noise = rng.normal(0.0, 0.015, size=(frames, 2))
        left = (0.08 * np.sin(2.0 * np.pi * 180.0 * t) + noise[:, 0]).astype(np.float32)
        right = (0.06 * np.sin(2.0 * np.pi * 1_000.0 * t) + noise[:, 1]).astype(np.float32)

        fallback = normalise_lufs_dbtp(
            left,
            right,
            sample_rate_hz=rate,
            target_lufs=DEFAULT_TARGET_LUFS,
            ceiling_dbtp=DEFAULT_CEILING_DBTP,
            use_native=False,
        )
        pcm_in = np.column_stack((left.astype(np.float64), right.astype(np.float64)))
        conformance_in = measure_ebu_mode(pcm_in, rate)
        assert conformance_in.integrated_lufs is not None
        assert abs(fallback.input_lufs - conformance_in.integrated_lufs) < 1e-6

        pcm_out = np.column_stack(
            (fallback.left.astype(np.float64), fallback.right.astype(np.float64))
        )
        conformance_out = measure_ebu_mode(pcm_out, rate)
        assert conformance_out.integrated_lufs is not None
        assert abs(fallback.output_lufs - conformance_out.integrated_lufs) < 1e-6

        native = normalise_lufs_dbtp(
            left,
            right,
            sample_rate_hz=rate,
            target_lufs=DEFAULT_TARGET_LUFS,
            ceiling_dbtp=DEFAULT_CEILING_DBTP,
            use_native=True,
        )
        assert abs(fallback.input_lufs - native.input_lufs) < 1e-6
        assert abs(fallback.output_lufs - native.output_lufs) < 1e-6


def test_quality_spectral_observation_detects_out_of_phase_19khz_ultrasonic_subcarrier() -> None:
    """Out-of-phase 19 kHz L/R subcarriers cancel in mono but appear in L/R and side spectra."""
    stereo_19k = _stereo_sine(48_000, 19_000.0, 0.5, amplitude=0.2, invert_right=True)
    config = QualityConfig(
        sample_rate_hz=48_000,
        high_band_hz=17_500.0,
        max_true_peak_dbtp=0.0,
        reject_polarity_warning=False,
    )
    report = analyze_pcm(stereo_19k, config)
    require_quality(report)

    spectral = report["spectral"]
    # Mono downmix (L + R) / 2 cancels the opposite-polarity 19 kHz subcarrier completely.
    assert spectral["high_band_fraction"] == 0.0
    # Per-channel and side spectra retain full visibility of the 19 kHz signal.
    assert len(spectral["channels"]) == 2
    assert spectral["channels"][0]["channel_index"] == 0
    assert spectral["channels"][1]["channel_index"] == 1
    assert spectral["channels"][0]["high_band_fraction"] > 0.99
    assert spectral["channels"][1]["high_band_fraction"] > 0.99
    assert spectral["channels"][0]["centroid_hz"] == pytest.approx(19_000.0, abs=25.0)
    assert spectral["max_channel_high_band_fraction"] > 0.99
    assert spectral["mid_side"]["mid_high_band_fraction"] == 0.0
    assert spectral["mid_side"]["side_high_band_fraction"] > 0.99
    assert spectral["mid_side"]["side_centroid_hz"] == pytest.approx(19_000.0, abs=25.0)

    # Mono input keeps optional multi-channel fields absent for v2 mono passport stability.
    mono_report = analyze_pcm(stereo_19k[:, :1], config)
    require_quality(mono_report)
    assert "channels" not in mono_report["spectral"]
    assert "mid_side" not in mono_report["spectral"]
    assert "max_channel_high_band_fraction" not in mono_report["spectral"]
    assert mono_report["spectral"]["high_band_fraction"] > 0.99


def test_lossless_container_validation_for_high_frequency_control_subcarriers() -> None:
    """Tracks declaring >= 17.5 kHz subcarriers require lossless WAV/FLAC at 48 or 96 kHz."""
    # Non-project content returns False for subcarrier declaration.
    assert declares_high_frequency_subcarrier(object()) is False

    # Audible-only tracks remain unrestricted (MP3 at 44.1 kHz / 48 kHz still validates).
    audible_mp3 = StudioExportManifest.model_validate(
        _project_manifest_payload(
            sample_rate_hz=44_100,
            export_format="mp3",
            parameters={"carrier_hz": 432.0, "label": "audible"},
        )
    )
    assert declares_high_frequency_subcarrier(audible_mp3.portable.content()) is False

    # High-frequency subcarrier tracks accept lossless WAV and FLAC at 48 kHz and 96 kHz.
    for rate in (48_000, 96_000):
        for fmt in ("wav", "flac"):
            manifest = StudioExportManifest.model_validate(
                _project_manifest_payload(
                    sample_rate_hz=rate,
                    export_format=fmt,
                    parameters={"carrier_hz": 200.0, "subcarrier_hz": 19_200.0},
                )
            )
            assert declares_high_frequency_subcarrier(manifest.portable.content()) is True
            validate_codec_for_subcarrier(fmt, rate, has_high_frequency_subcarrier=True)

    # Lossy MP3 export is refused for a track declaring a high-frequency subcarrier.
    with pytest.raises(ValidationError, match="lossless WAV or FLAC"):
        StudioExportManifest.model_validate(
            _project_manifest_payload(
                sample_rate_hz=48_000,
                export_format="mp3",
                parameters={"carrier_hz": 200.0, "subcarrier_hz": 19_200.0},
            )
        )

    # 44.1 kHz container is refused for a track declaring a high-frequency subcarrier.
    with pytest.raises(ValidationError, match="48000 or 96000 Hz"):
        StudioExportManifest.model_validate(
            _project_manifest_payload(
                sample_rate_hz=44_100,
                export_format="wav",
                parameters={"carrier_hz": 200.0, "subcarrier_hz": 19_200.0},
            )
        )

    # Direct codec boundary guard also refuses lossy codecs & unsupported clocks cleanly.
    validate_subcarrier_export_container(
        export_format="mp3",
        sample_rate_hz=44_100,
        has_high_frequency_subcarrier=False,
    )
    with pytest.raises(StudioExportRenderError, match="lossless WAV or FLAC"):
        validate_codec_for_subcarrier("mp3", 48_000, has_high_frequency_subcarrier=True)
    with pytest.raises(StudioExportRenderError, match="48000 or 96000 Hz"):
        validate_codec_for_subcarrier("flac", 44_100, has_high_frequency_subcarrier=True)
