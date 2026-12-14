# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video audio-evidence tests
"""Real stereo-phase evidence for the paid programme-video audio contract."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audiovisual.programme_video_audio import (
    ProgrammeVideoAudioError,
    measure_interchannel_beat,
)


def test_analytic_beat_measurement_handles_even_and_odd_windows() -> None:
    """Measure stereo beat frequency on even and odd windows and reject mismatched lengths."""
    time = np.arange(48_000 * 3 + 1, dtype=np.float64) / 48_000
    left = np.sin(2.0 * np.pi * 427.0 * time)
    right = np.sin(2.0 * np.pi * 437.0 * time)
    assert measure_interchannel_beat(left[:-1], right[:-1]) == pytest.approx(10.0, abs=1e-4)
    assert measure_interchannel_beat(left, right) == pytest.approx(10.0, abs=1e-4)
    with pytest.raises(ProgrammeVideoAudioError, match="equal stereo"):
        measure_interchannel_beat(left, right[:-1])
