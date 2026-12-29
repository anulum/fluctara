# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compatibility
"""CCW Standalone immersive experience compatibility service.

The service reports the supported immersive choices, recommends bone-conduction settings
and holds the sample rate immersive audio is rendered at. The renders live in
:mod:`fluctara.immersive.immersive_audio`.
"""

from __future__ import annotations

from typing import Any

from fluctara.first_use import made_once
from fluctara.immersive.immersive_audio import (
    SAMPLE_RATE,
    ASMRTrigger,
    JourneyTheme,
    JourneyType,
    NoiseColour,
    check_sample_rate,
)


class ImmersiveCompatService:
    """Immersive catalogue, bone-conduction advice and render sample rate."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        """Keep the sample rate, which must carry the 8 kHz scratching band."""
        check_sample_rate(sample_rate)
        self._sample_rate = sample_rate

    @property
    def sample_rate(self) -> int:
        """Return the sample rate of immersive audio in hertz."""
        return self._sample_rate

    def status(self) -> dict[str, Any]:
        """Return the phase, sample rate and every supported choice."""
        return {
            "phase": 38,
            "name": "Immersive Experience",
            "available": True,
            "sample_rate": self._sample_rate,
            "supported": {
                "journey_types": [item.value for item in JourneyType],
                "noise_colors": [item.value for item in NoiseColour],
                "asmr_triggers": [item.value for item in ASMRTrigger],
                "journey_themes": [item.value for item in JourneyTheme],
            },
        }

    def bone_conduction_optimize(self, base_frequency: float) -> dict[str, Any]:
        """Return equalisation and amplitude advice for bone-conduction playback."""
        if base_frequency < 50.0 or base_frequency > 500.0:
            raise ValueError("base_frequency must be in [50, 500] Hz")
        return {
            "base_frequency": base_frequency,
            "recommended_eq": {
                "low_shelf_db": +3.0 if base_frequency < 150 else +1.5,
                "mid_db": 0.0,
                "high_shelf_db": -2.0,
            },
            "recommended_amplitude": 0.7 if base_frequency < 200 else 0.6,
            "transducer_hint": "bone_conduction_v2",
            "comfort_window_minutes": 30,
        }


_service: ImmersiveCompatService | None = None


@made_once
def get_immersive_compat_service() -> ImmersiveCompatService:
    """Return the process-wide immersive service, creating it on first use."""
    global _service
    if _service is None:
        _service = ImmersiveCompatService()
    return _service
