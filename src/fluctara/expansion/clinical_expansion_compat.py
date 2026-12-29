# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility
"""Standalone-compatible clinical expansion service.

The service reports the clinical expansion catalogue and the sample rate its audio is
rendered at. The renders themselves live in
:mod:`fluctara.expansion.clinical_expansion_audio`.
"""

from __future__ import annotations

from typing import Any

from fluctara.expansion.clinical_expansion_audio import (
    HIGHEST_PARTIAL_HZ,
    SAMPLE_RATE,
    AddictionType,
    PainType,
    PsychedelicSubstance,
)
from fluctara.first_use import made_once

CLINICAL_TYPES = (
    "pain_management",
    "endorphin_release",
    "psychedelic_session",
    "psychedelic_integration",
    "craving_reduction",
    "neuroplasticity",
    "vagal_toning",
    "grounding",
    "sensory_regulation",
    "social_anxiety_support",
    "gait_entrainment",
    "adaptive_gait",
)


class ClinicalExpansionCompatService:
    """Catalogue of the clinical expansion renders and the rate they are rendered at."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        """Keep the sample rate, which must carry the highest partial of every render."""
        if sample_rate <= 2.0 * HIGHEST_PARTIAL_HZ:
            raise ValueError(f"sample_rate must exceed {2.0 * HIGHEST_PARTIAL_HZ:g} Hz")
        self._sample_rate = sample_rate

    @property
    def sample_rate(self) -> int:
        """Return the sample rate of clinical expansion audio in hertz."""
        return self._sample_rate

    def get_status(self) -> dict[str, Any]:
        """Return the phase, components, clinical types, pain types, substances and addictions."""
        return {
            "phase": 40,
            "name": "Clinical Expansion",
            "version": "1.0.0",
            "components": {
                "pain_management": True,
                "psychedelic_therapy": True,
                "addiction_recovery": True,
                "ptsd_support": True,
                "autism_sensory": True,
                "parkinson_gait": True,
            },
            "clinical_types": list(CLINICAL_TYPES),
            "pain_types": [item.value for item in PainType],
            "psychedelic_substances": [item.value for item in PsychedelicSubstance],
            "addiction_types": [item.value for item in AddictionType],
        }


_service: ClinicalExpansionCompatService | None = None


@made_once
def get_clinical_expansion_compat_service() -> ClinicalExpansionCompatService:
    """Return the process-wide clinical expansion service, creating it on first use."""
    global _service
    if _service is None:
        _service = ClinicalExpansionCompatService()
    return _service
