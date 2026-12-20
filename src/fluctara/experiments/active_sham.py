# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Active and matched sham loops of a double-blind personal study
"""Render the two arms of a double-blind study as loudness-matched, seamless stereo loops.

Arm A, the active arm, plays a binaural beat: the left ear at the carrier and the right ear
one beat higher. Arm B, the sham, plays both ears at the centre of those two tones with a
constant interaural phase, so the ears hear the same pitch region and stereo width without
any periodic beat. Both loops are scaled to the same integrated loudness (ITU-R BS.1770,
-16 LUFS within 0.05 LU) and checked against a true-peak ceiling of -1 dBTP with the
measurements of :mod:`fluctara.audio.conformance`.

Carrier and beat lie on a 0.5 Hz grid (:class:`fluctara.contracts.self_tracking_study.
AudioPreset`), so every tone completes whole cycles in the 20 s loop and the player can
repeat it for the whole session without a click. Rendering is deterministic: the same
preset and arm give the same samples and the same WAV bytes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fluctara.audio.conformance import integrated_loudness, true_peak_linear
from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.contracts.self_tracking_study import ConditionCode, FrozenAudioPreset

SHAM_INTERAURAL_PHASE = math.pi / 2
"""Constant phase between the sham's ears: stereo width without a periodic beat."""

LOUDNESS_TOLERANCE_LU = 0.05
"""How far either arm may sit from the preset's target loudness."""

FloatArray = npt.NDArray[np.float64]


class ArmRenderError(ValueError):
    """An arm could not meet the preset's loudness or true-peak limits."""


@dataclass(frozen=True)
class ArmLoop:
    """One arm's rendered loop and its measurements."""

    arm: ConditionCode
    samples: FloatArray
    sample_rate_hz: int
    integrated_lufs: float
    true_peak_dbtp: float

    def wav(self) -> bytes:
        """Return the loop as deterministic 16-bit stereo WAV bytes."""
        return stereo_to_wav_bytes(
            self.samples[:, 0].astype(np.float32),
            self.samples[:, 1].astype(np.float32),
            self.sample_rate_hz,
            16,
        )


def _tones(preset: FrozenAudioPreset, arm: ConditionCode) -> FloatArray:
    """Return the arm's unscaled stereo loop, one row per frame."""
    frames = preset.loop_seconds * preset.sample_rate_hz
    t = np.arange(frames, dtype=np.float64) / preset.sample_rate_hz
    if arm is ConditionCode.A:
        left = np.sin(2.0 * math.pi * preset.carrier_hz * t)
        right = np.sin(2.0 * math.pi * (preset.carrier_hz + preset.beat_hz) * t)
    elif arm is ConditionCode.B:
        centre = preset.carrier_hz + preset.beat_hz / 2.0
        left = np.sin(2.0 * math.pi * centre * t)
        right = np.sin(2.0 * math.pi * centre * t + SHAM_INTERAURAL_PHASE)
    else:
        raise ValueError("only arm A (active) or arm B (sham) can be rendered")
    return np.column_stack((left, right))


def render_arm(preset: FrozenAudioPreset, arm: ConditionCode) -> ArmLoop:
    """Render one arm at the preset's target loudness and check its true peak.

    Parameters
    ----------
    preset : FrozenAudioPreset
        The audio preset frozen into the study's protocol.
    arm : ConditionCode
        ``ConditionCode.A`` for the active beat, ``ConditionCode.B`` for the sham.

    Returns
    -------
    ArmLoop
        The scaled loop with its measured integrated loudness and true peak.

    Raises
    ------
    ArmRenderError
        If the scaled loop misses the target loudness or exceeds the true-peak ceiling.
    """
    tones = _tones(preset, arm)
    rate = preset.sample_rate_hz
    unscaled = integrated_loudness(tones, rate)
    if unscaled is None:
        raise ArmRenderError("the loop has no measurable loudness")
    samples = tones * 10.0 ** ((preset.target_lufs - unscaled) / 20.0)
    loudness = integrated_loudness(samples, rate)
    peak_dbtp = 20.0 * math.log10(true_peak_linear(samples, rate))
    if loudness is None or abs(loudness - preset.target_lufs) > LOUDNESS_TOLERANCE_LU:
        raise ArmRenderError("the loop misses the target loudness")
    if peak_dbtp > preset.true_peak_ceiling_dbtp:
        raise ArmRenderError("the loop exceeds the true-peak ceiling")
    return ArmLoop(arm, samples, rate, loudness, peak_dbtp)
