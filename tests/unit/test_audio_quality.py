# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Unit tests for objective audio-quality observations."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audio.quality import cycle_alignment_error, inspect_wav, observe_seam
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
