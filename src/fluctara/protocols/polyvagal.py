# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polyvagal
"""Polyvagal state classifier (Porges 2011).

Distinguishes three autonomic states from HRV patterns:
- Ventral vagal (social engagement): high RMSSD, high HF, normal RR
- Sympathetic (fight/flight): low RMSSD, high LF/HF, elevated HR
- Dorsal vagal (freeze/shutdown): very low RMSSD, low total power, bradycardia

Used for protocol selection: the classified autonomic state gates which
entrainment approach is appropriate.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PolyvagalState(StrEnum):
    """Autonomic states of the polyvagal model."""

    VENTRAL_VAGAL = "ventral_vagal"
    SYMPATHETIC = "sympathetic"
    DORSAL_VAGAL = "dorsal_vagal"
    MIXED = "mixed"


@dataclass
class PolyvagalAssessment:
    """A classified state with its confidence (0–1), the inputs, the reason and a protocol."""

    state: PolyvagalState
    confidence: float  # 0–1
    rmssd_ms: float
    hf_power: float
    respiratory_rate: float
    rationale: str
    recommended_protocol: str


# Thresholds derived from Porges (2011), Beauchaine (2001), Laborde et al. (2017)
_VENTRAL_RMSSD_MIN = 30.0  # ms
_VENTRAL_HF_MIN = 0.15  # normalised HF power
_SYMPATHETIC_RMSSD_MAX = 25.0
_DORSAL_RMSSD_MAX = 12.0
_DORSAL_HR_MAX = 55.0  # bradycardia threshold


class PolyvagalClassifier:
    """Classify autonomic state from HRV metrics."""

    def classify(
        self,
        rmssd_ms: float,
        hf_power: float,
        respiratory_rate: float,
        heart_rate_bpm: float = 70.0,
    ) -> PolyvagalAssessment:
        """Classify from RMSSD (ms), HF power and heart rate; breathing rate is only reported."""
        # Classification hierarchy (Porges 2011): Dorsal > Sympathetic > Ventral > Mixed
        # Dorsal checked first: freeze state takes priority if bradycardia present

        # Dorsal vagal: very low variability + bradycardia
        if rmssd_ms < _DORSAL_RMSSD_MAX and heart_rate_bpm < _DORSAL_HR_MAX:
            return PolyvagalAssessment(
                state=PolyvagalState.DORSAL_VAGAL,
                confidence=min(1.0, (1.0 - rmssd_ms / _DORSAL_RMSSD_MAX) * 0.7 + 0.3),
                rmssd_ms=rmssd_ms,
                hf_power=hf_power,
                respiratory_rate=respiratory_rate,
                rationale="Very low HRV with bradycardia indicates dorsal vagal (freeze) state",
                recommended_protocol="vagal_toning",
            )

        # Sympathetic: low RMSSD, elevated HR
        if rmssd_ms < _SYMPATHETIC_RMSSD_MAX:
            conf = min(1.0, (1.0 - rmssd_ms / _SYMPATHETIC_RMSSD_MAX) * 0.6 + 0.4)
            return PolyvagalAssessment(
                state=PolyvagalState.SYMPATHETIC,
                confidence=conf,
                rmssd_ms=rmssd_ms,
                hf_power=hf_power,
                respiratory_rate=respiratory_rate,
                rationale="Low RMSSD indicates sympathetic dominance (fight/flight)",
                recommended_protocol="coherence_breathing",
            )

        # Ventral vagal: high RMSSD + sufficient HF
        if rmssd_ms >= _VENTRAL_RMSSD_MIN and hf_power >= _VENTRAL_HF_MIN:
            conf = min(1.0, (rmssd_ms - _VENTRAL_RMSSD_MIN) / 30.0 * 0.5 + 0.5)
            return PolyvagalAssessment(
                state=PolyvagalState.VENTRAL_VAGAL,
                confidence=conf,
                rmssd_ms=rmssd_ms,
                hf_power=hf_power,
                respiratory_rate=respiratory_rate,
                rationale=(
                    "High RMSSD and HF power indicate ventral vagal (social engagement) state"
                ),
                recommended_protocol="focus",
            )

        # Mixed: doesn't clearly fit any category
        return PolyvagalAssessment(
            state=PolyvagalState.MIXED,
            confidence=0.4,
            rmssd_ms=rmssd_ms,
            hf_power=hf_power,
            respiratory_rate=respiratory_rate,
            rationale="Mixed autonomic state — not clearly dominant in any branch",
            recommended_protocol="balance",
        )
