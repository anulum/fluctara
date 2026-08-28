# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Unit tests for objective audio-quality observations."""

from __future__ import annotations

import json

import numpy as np
import pytest

from fluctara.audio.quality import (
    AudioQualityViolation,
    QualityConfig,
    analyze_pcm,
    cycle_alignment_error,
    inspect_wav,
    observe_codec_survival,
    observe_seam,
    plan_mastering_gain,
    require_quality,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes


def test_seam_observation_separates_sample_and_slope_jumps() -> None:
    samples = np.array([0.0, 0.1, 0.2, 0.8, 0.7, 0.6], dtype=np.float64)
    result = observe_seam(samples, 3, 100)
    assert result.sample_jump == pytest.approx(0.6)
    assert result.slope_jump == pytest.approx(-0.2)
    assert result.jump_over_derivative_rms > 1.0


def test_cycle_alignment_is_metadata_not_audibility_claim() -> None:
    assert cycle_alignment_error([200.0, 210.0], 44_100, 44_100) == 0.0
    assert cycle_alignment_error([200.25], 44_100, 44_100) == pytest.approx(0.25)


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_inspect_wav_covers_every_shipping_wav_encoding(bit_depth: int) -> None:
    left = np.array([0.0, 0.25, -0.5, 0.75], dtype=np.float32)
    right = -left
    report = inspect_wav(stereo_to_wav_bytes(left, right, 48_000, bit_depth))
    assert report["audio_format"] == (3 if bit_depth == 32 else 1)
    assert report["sample_rate"] == 48_000
    assert report["bit_depth"] == bit_depth
    assert report["channel_order"] == ["left", "right"]
    assert report["frames"] == 4
    assert report["duration_s"] == pytest.approx(4 / 48_000)
    assert report["true_peak_dbtp"] is None


def test_inspect_wav_rejects_ambiguous_channel_order() -> None:
    samples = np.zeros(8, dtype=np.float32)
    wav = stereo_to_wav_bytes(samples, samples, 8_000, 16)
    with pytest.raises(ValueError, match="one unique label"):
        inspect_wav(wav, channel_order=["same", "same"])


def _quality_fixture(sample_rate: int = 48_000, seconds: float = 1.0) -> np.ndarray:
    frames = round(sample_rate * seconds)
    time = np.arange(frames, dtype=np.float64) / sample_rate
    return np.column_stack(
        [
            0.1 * np.sin(2.0 * np.pi * 997.0 * time),
            0.1 * np.sin(2.0 * np.pi * 1_013.0 * time + 0.4),
        ]
    )


def test_v2_report_is_deterministic_hash_bound_and_unit_explicit() -> None:
    config = QualityConfig(max_true_peak_dbtp=0.0)
    samples = _quality_fixture()
    first = analyze_pcm(samples, config, boundaries=[24_000])
    second = analyze_pcm(samples, config, boundaries=[24_000])
    assert first == second
    assert first["schema_version"] == "fluctara.audio-quality-report.v2"
    assert first["algorithm"] == "fluctara-aqk-bs1770-5-v2"
    assert len(first["audio_sha256"]) == 64
    assert len(first["configuration_sha256"]) == 64
    assert len(first["receipt_sha256"]) == 64
    assert first["integrated_lufs"] is not None
    assert first["true_peak_dbtp"] is not None
    assert first["spectral"]["window_frames"] == 2_048


def test_quality_gate_fails_closed_on_threshold_and_fingerprint() -> None:
    report = analyze_pcm(
        _quality_fixture(seconds=0.5) * 8.0,
        QualityConfig(
            max_sample_peak_linear=0.5,
            max_true_peak_dbtp=-6.0,
            expected_audio_sha256="00" * 32,
        ),
    )
    assert not report["passed"]
    metrics = {item["metric"] for item in report["violations"]}
    assert {"sample_peak_linear", "true_peak_dbtp", "audio_sha256"} <= metrics
    with pytest.raises(AudioQualityViolation, match="audio quality gate failed"):
        require_quality(report)
    with pytest.raises(AudioQualityViolation, match="modified quality receipt"):
        require_quality({"passed": True})


def test_quality_receipt_rejects_metric_or_decision_tampering() -> None:
    report = analyze_pcm(_quality_fixture(), QualityConfig(max_true_peak_dbtp=0.0))
    require_quality(json.loads(json.dumps(report)))
    tampered_metric = report | {"sample_peak_linear": 0.0}
    with pytest.raises(AudioQualityViolation, match="modified quality receipt"):
        require_quality(tampered_metric)
    tampered_decision = report | {"passed": False}
    with pytest.raises(ValueError, match="modified"):
        plan_mastering_gain(tampered_decision, -14.0, -1.0)


def test_uniform_gain_mastering_plan_respects_true_peak_ceiling() -> None:
    report = analyze_pcm(_quality_fixture(), QualityConfig(max_true_peak_dbtp=0.0))
    plan = plan_mastering_gain(report, -5.0, -3.0)
    assert plan["phase_and_channel_transform"] == "none; uniform gain only"
    assert plan["predicted_true_peak_dbtp"] <= -3.0 + 1.0e-12


def test_codec_survival_detects_stereo_channel_swap() -> None:
    reference = _quality_fixture(seconds=0.1)
    observation = observe_codec_survival(reference, reference[:, ::-1])
    assert observation["suspected_channel_swap"]
    assert observation["frames_compared"] == 4_800


def test_codec_survival_reports_host_reproducible_measurements() -> None:
    """The reduction-derived measures carry a fixed reported precision.

    `snr_db` and the per-channel correlation are `np.sum` reductions, so their
    last ulp depends on the host's SIMD width and NumPy build. The soundscape
    passport embeds them verbatim and hashes the result as a reproducible-build
    claim, so an unrounded value made that digest disagree between a workstation
    and a CI runner. Quantisation is what keeps the digest a property of the
    audio rather than of the machine that measured it.
    """
    reference = _quality_fixture(seconds=0.05)
    decoded = reference + 1.0e-4
    observation = observe_codec_survival(reference, decoded)

    snr_db = observation["snr_db"]
    assert snr_db is not None
    assert snr_db == round(snr_db, 6)
    for correlation in observation["correlation_by_channel"]:
        assert correlation == round(correlation, 12)

    # A perturbation far below the reported precision must not move the report.
    nudged = observe_codec_survival(reference, decoded + 1.0e-15)
    assert nudged["snr_db"] == snr_db
    assert nudged["correlation_by_channel"] == observation["correlation_by_channel"]


def test_multichannel_quality_keeps_every_route_and_pair_visible() -> None:
    stereo = _quality_fixture(seconds=0.1)
    four_channel = np.column_stack([stereo, stereo[:, 0] * 0.5, stereo[:, 1] * -0.5])
    report = analyze_pcm(
        four_channel,
        QualityConfig(max_true_peak_dbtp=0.0, reject_polarity_warning=False),
    )
    assert report["channels"] == 4
    assert len(report["channel_observations"]) == 4
    assert len(report["channel_pair_observations"]) == 6
    assert report["integrated_lufs"] is None
    assert "declared mono, stereo, 5.0, or 5.1" in report["loudness_method"]
    assert any(pair["polarity_warning"] for pair in report["channel_pair_observations"])
    assert report["passed"]


def test_v2_quality_rejects_invalid_shape_samples_and_config() -> None:
    with pytest.raises(ValueError, match="frame-by-channel"):
        analyze_pcm(np.zeros(10, dtype=np.float64), QualityConfig())
    invalid = _quality_fixture(seconds=0.1)
    invalid[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        analyze_pcm(invalid, QualityConfig())
    with pytest.raises(ValueError, match="Nyquist"):
        analyze_pcm(_quality_fixture(), QualityConfig(high_band_hz=30_000.0))
