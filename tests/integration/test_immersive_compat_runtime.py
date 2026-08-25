# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive compatibility runtime tests
"""Exercise the public immersive service in Python and compiled runtimes."""

from __future__ import annotations

import wave
from io import BytesIO

import pytest

from fluctara.immersive.compat import ImmersiveCompatService, get_immersive_compat_service

SAMPLE_RATE = 8_000
DURATION_MINUTES = 0.001
EXPECTED_FRAMES = 480


def _assert_stereo_wav(payload: bytes) -> None:
    with wave.open(BytesIO(payload), "rb") as wav_file:
        assert wav_file.getnchannels() == 2
        assert wav_file.getsampwidth() == 2
        assert wav_file.getframerate() == SAMPLE_RATE
        assert wav_file.getnframes() == EXPECTED_FRAMES


def test_immersive_status_describes_every_supported_public_choice() -> None:
    status = ImmersiveCompatService(sample_rate=SAMPLE_RATE).status()

    assert status == {
        "phase": 38,
        "name": "Immersive Experience",
        "available": True,
        "sample_rate": SAMPLE_RATE,
        "supported": {
            "journey_types": ["orbit", "spiral", "random_walk", "figure_eight", "vertical"],
            "noise_colors": ["white", "pink", "brown", "blue", "violet", "grey"],
            "asmr_triggers": [
                "tapping",
                "scratching",
                "water",
                "rain",
                "whisper",
                "nature",
                "fire",
            ],
            "journey_themes": ["forest", "ocean", "space", "temple", "cave", "mountain"],
        },
    }


def test_orbit_spatial_audio_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_spatial_audio(DURATION_MINUTES, "orbit", 200.0))


def test_spiral_spatial_audio_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_spatial_audio(DURATION_MINUTES, "spiral", 200.0))


def test_figure_eight_spatial_audio_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_spatial_audio(DURATION_MINUTES, "figure_eight", 200.0))


def test_vertical_spatial_audio_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_spatial_audio(DURATION_MINUTES, "vertical", 200.0))


def test_random_walk_spatial_audio_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_spatial_audio(DURATION_MINUTES, "random_walk", 200.0))


def test_spatial_audio_rejects_an_unknown_journey_type() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    with pytest.raises(ValueError, match="unknown journey_type 'teleport'"):
        service.generate_spatial_audio(DURATION_MINUTES, "teleport", 200.0)


def test_grey_noise_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_colored_noise(DURATION_MINUTES, "grey", 0.2))


def test_brown_noise_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_colored_noise(DURATION_MINUTES, "brown", 0.2))


def test_white_noise_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_colored_noise(DURATION_MINUTES, "white", 0.2))


def test_colored_noise_rejects_an_unknown_color() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    with pytest.raises(ValueError, match="unknown noise_color 'green'"):
        service.generate_colored_noise(DURATION_MINUTES, "green", 0.2)


def test_rain_asmr_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_asmr(DURATION_MINUTES, "rain", 0.2))


def test_asmr_rejects_an_unknown_trigger() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    with pytest.raises(ValueError, match="unknown trigger_type 'silence'"):
        service.generate_asmr(DURATION_MINUTES, "silence", 0.2)


def test_forest_journey_is_a_stereo_wav() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    _assert_stereo_wav(service.generate_journey(DURATION_MINUTES, "forest", 0.2))


def test_journey_rejects_an_unknown_theme() -> None:
    service = ImmersiveCompatService(sample_rate=SAMPLE_RATE)

    with pytest.raises(ValueError, match="unknown theme 'desert'"):
        service.generate_journey(DURATION_MINUTES, "desert", 0.2)


def test_bone_conduction_low_frequency_uses_stronger_low_shelf_and_amplitude() -> None:
    result = ImmersiveCompatService().bone_conduction_optimize(100.0)

    assert result["recommended_eq"]["low_shelf_db"] == 3.0
    assert result["recommended_amplitude"] == 0.7


def test_bone_conduction_mid_frequency_reduces_only_the_low_shelf() -> None:
    result = ImmersiveCompatService().bone_conduction_optimize(175.0)

    assert result["recommended_eq"]["low_shelf_db"] == 1.5
    assert result["recommended_amplitude"] == 0.7


def test_bone_conduction_high_frequency_reduces_recommended_amplitude() -> None:
    result = ImmersiveCompatService().bone_conduction_optimize(400.0)

    assert result["recommended_eq"]["low_shelf_db"] == 1.5
    assert result["recommended_amplitude"] == 0.6


def test_bone_conduction_rejects_a_frequency_below_its_comfort_window() -> None:
    with pytest.raises(ValueError, match=r"base_frequency must be in \[50, 500\] Hz"):
        ImmersiveCompatService().bone_conduction_optimize(49.0)


def test_bone_conduction_rejects_a_frequency_above_its_comfort_window() -> None:
    with pytest.raises(ValueError, match=r"base_frequency must be in \[50, 500\] Hz"):
        ImmersiveCompatService().bone_conduction_optimize(501.0)


def test_immersive_service_provider_reuses_its_public_instance() -> None:
    first = get_immersive_compat_service()
    second = get_immersive_compat_service()

    assert second is first
