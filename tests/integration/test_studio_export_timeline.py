# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual compiled/reference timeline and player seed qualification
"""Exercise supported bodies, loop clocks, audibility and original player noise seeds."""

import time
from collections.abc import Callable
from typing import cast

import numpy as np
import pytest

from fluctara.audio.pcm_stream import BitDepth
from fluctara.contracts.studio_timeline import StudioTimelineContent
from fluctara.studio.export_streams import NoiseConfiguration, NoiseStream
from fluctara.studio.export_timeline import timeline_wav_stream


def content(rate: int, curve: str = "linear", *, loop: bool = False) -> StudioTimelineContent:
    """Author every supported carrier/noise body with real frame-bounded gain automation."""
    bodies: tuple[dict[str, object], ...] = (
        {"type": "binaural", "carrier_hz": 220.0, "beat_hz": 10.0, "amplitude": 0.25},
        {"type": "noise", "color": "white", "amplitude": 0.25},
        {
            "type": "isochronic",
            "carrier_hz": 220.0,
            "pulse_hz": 1.6,
            "duty_cycle": 0.5,
            "amplitude": 0.25,
        },
        {"type": "solfeggio", "frequency_hz": 528.0, "amplitude": 0.25},
    )
    length = rate // 10
    return StudioTimelineContent.model_validate(
        {
            "title": "Complete original carrier clock",
            "sample_rate_hz": rate,
            "master_volume": 0.8,
            "loop": loop,
            "markers": [],
            "scenes": [
                {
                    "id": str(index),
                    "label": str(index),
                    "duration_frames": length,
                    "transition_frames": rate // 50,
                    "transition_curve": curve,
                    "body": body,
                    "muted": False,
                    "solo": False,
                    "volume": [
                        {"frame": 0, "value": 1.0, "rule": "step"},
                        {"frame": length // 2, "value": 0.25, "rule": "linear"},
                        {"frame": length * 3 // 4, "value": 0.5, "rule": "step"},
                    ],
                }
                for index, body in enumerate(bodies)
            ],
        }
    )


def checkpoint() -> Callable[[], None]:
    """Bound each actual native/reference render to a fifteen-second monotonic budget."""
    deadline = time.monotonic() + 120

    def check() -> None:
        """Refuse a genuinely elapsed render budget."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Timeline qualification budget expired")

    return check


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("curve", ["linear", "logarithmic", "raised-cosine", "hold"])
@pytest.mark.parametrize("bits", [16, 24, 32])
def test_native_and_reference_match_all_bodies_curves_loops_and_gain_knots(
    rate: int,
    curve: str,
    bits: BitDepth,
) -> None:
    """Compiled original algorithms and explicit reference produce identical finite PCM."""
    document = content(rate, curve, loop=True)
    native = timeline_wav_stream(document, cycles=2, bit_depth=bits, checkpoint=checkpoint())
    reference = timeline_wav_stream(
        document, cycles=2, bit_depth=bits, checkpoint=checkpoint(), backend="python"
    )
    assert b"".join(native.iter_bytes()) == b"".join(reference.iter_bytes())
    assert native.frame_count == rate * 8 // 10
    assert native.content_length == 44 + native.frame_count * 2 * (bits // 8)


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("cycle", [0, 1])
def test_noise_interval_uses_exact_original_player_scene_and_cycle_seed(
    rate: int, cycle: int
) -> None:
    """A real native noise interval matches the player's Math.imul-indexed reset seed."""
    document = content(rate, loop=True)
    stream = timeline_wav_stream(document, cycles=2, bit_depth=32, checkpoint=checkpoint())
    pcm = np.concatenate(list(stream.blocks()), axis=1)
    # Scene index1: (42 + Math.imul(2,0x9e3779b1) + cycle) >>> 0.
    seed = (42 + 2 * 0x9E3779B1 + cycle) & 0xFFFFFFFF
    noise = NoiseStream(NoiseConfiguration(color="white", seed=seed, amplitude=0.25))
    expected = noise.generate(rate // 10)
    start = cycle * rate * 4 // 10 + rate // 10
    # Middle of the isolated scene: entry and outgoing ramps are complete.
    local = rate * 3 // 50
    length = 64
    # After the arriving linear knot at.05s, gain holds.25 until the.075s step.
    wanted = expected[local : local + length] * np.float32(0.25) * np.float32(0.8)
    np.testing.assert_array_equal(pcm[0, start + local : start + local + length], wanted)
    np.testing.assert_array_equal(pcm[1, start + local : start + local + length], wanted)


@pytest.mark.parametrize("control", ["mute", "solo"])
def test_silent_scenes_keep_time_and_original_phase_for_later_audible_scene(control: str) -> None:
    """Audibility changes zero the selected signal without moving later clock/phase."""
    document = content(44100)
    scenes = list(document.scenes)
    if control == "mute":
        scenes[0] = scenes[0].model_copy(update={"muted": True})
    else:
        scenes[2] = scenes[2].model_copy(update={"solo": True})
    altered = document.model_copy(update={"scenes": scenes})
    original = timeline_wav_stream(document, cycles=1, bit_depth=32, checkpoint=checkpoint())
    muted = timeline_wav_stream(altered, cycles=1, bit_depth=32, checkpoint=checkpoint())
    first = np.concatenate(list(original.blocks()), axis=1)
    second = np.concatenate(list(muted.blocks()), axis=1)
    assert np.count_nonzero(second[:, 1000:3000]) == 0
    np.testing.assert_array_equal(first[:, 10000:12000], second[:, 10000:12000])
    assert original.frame_count == muted.frame_count


@pytest.mark.parametrize("cycles", [0, 33, True, 1.5, 2])
def test_invalid_or_unauthored_repeat_refuses_before_render(cycles: object) -> None:
    """Public finite scope rejects bool/fractional/unbounded or unauthored loop repetition."""
    with pytest.raises(ValueError):
        timeline_wav_stream(
            content(44100), cycles=cast(int, cycles), bit_depth=24, checkpoint=checkpoint()
        )
