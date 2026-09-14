# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive compatibility runtime tests
"""Exercise the public immersive service: catalogue, bone-conduction advice, sample rate."""

from __future__ import annotations

import pytest

from fluctara.immersive.compat import ImmersiveCompatService, get_immersive_compat_service


def test_immersive_status_describes_every_supported_public_choice() -> None:
    """The status names the phase, the sample rate and every supported choice."""
    status = ImmersiveCompatService(sample_rate=22_050).status()

    assert status == {
        "phase": 38,
        "name": "Immersive Experience",
        "available": True,
        "sample_rate": 22_050,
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


def test_service_refuses_a_sample_rate_below_the_scratching_band() -> None:
    """Immersive audio needs more than 16 kHz; the default is 44.1 kHz."""
    with pytest.raises(ValueError, match="16001"):
        ImmersiveCompatService(sample_rate=16_000)
    assert ImmersiveCompatService().sample_rate == 44_100


@pytest.mark.parametrize("frequency", [49.0, 501.0])
def test_bone_conduction_rejects_a_frequency_outside_its_comfort_window(frequency: float) -> None:
    """Advice exists only from 50 Hz to 500 Hz."""
    with pytest.raises(ValueError, match=r"base_frequency must be in \[50, 500\] Hz"):
        ImmersiveCompatService().bone_conduction_optimize(frequency)


def test_bone_conduction_advice_keeps_its_fixed_fields() -> None:
    """Advice carries the mid and high shelves, transducer hint and comfort window."""
    result = ImmersiveCompatService().bone_conduction_optimize(100.0)
    assert result["recommended_eq"] == {"low_shelf_db": 3.0, "mid_db": 0.0, "high_shelf_db": -2.0}
    assert result["transducer_hint"] == "bone_conduction_v2"
    assert result["comfort_window_minutes"] == 30


def test_immersive_service_provider_reuses_its_public_instance() -> None:
    """The provider returns one process-wide service."""
    assert get_immersive_compat_service() is get_immersive_compat_service()
