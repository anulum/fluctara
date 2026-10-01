# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS editorial catalogue
"""Declared protocol controls and editorial goal labels, without efficacy predictions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GOAL_DESCRIPTIONS = {
    "relaxation": "An aim chosen by the user: relaxation.",
    "focus": "An aim chosen by the user: focus.",
    "sleep": "An aim chosen by the user: sleep preparation.",
    "meditation": "An aim chosen by the user: meditation.",
    "creativity": "An aim chosen by the user: creativity.",
    "energy": "An aim chosen by the user: alertness.",
    "stress_relief": "An aim chosen by the user: stress relief.",
    "cognitive_enhancement": "A legacy goal name; no cognitive benefit is predicted.",
    "gamma_stimulation": "Declared 40 Hz stimulation; no entrainment is presumed.",
}

GOAL_ALIASES = {
    "relax": "relaxation",
    "relaxation": "relaxation",
    "focus": "focus",
    "sleep": "sleep",
    "meditate": "meditation",
    "meditation": "meditation",
    "creativity": "creativity",
    "energy": "energy",
    "stress_relief": "stress_relief",
    "stress-relief": "stress_relief",
    "cognitive_enhancement": "cognitive_enhancement",
    "cognitive-enhancement": "cognitive_enhancement",
    "gamma_stimulation": "gamma_stimulation",
    "gamma-stimulation": "gamma_stimulation",
}


@dataclass(frozen=True)
class ARSISProtocolSpec:
    """One editorial protocol suggestion; frequency is declared, not measured.

    Attributes
    ----------
    protocol_name : str
        Stable editorial catalogue name.
    internal_protocol_id : str
        Existing engine protocol id associated with the suggestion.
    goal : str
        Declared editorial goal; no clinical benefit is promised.
    frequency_hz : float
        Declared frequency in Hz, not an observed delivered frequency.
    duration_minutes : int
        Declared duration in minutes, not proof of completed playback.
    best_times : tuple[str, ...]
        Editorial clock-bucket tags used for scheduling rank.
    target_states : tuple[str, ...]
        Editorial context tags used for ranking.
    description : str
        Human-readable declared-control or traditional interpretation text.
    """

    protocol_name: str
    internal_protocol_id: str
    goal: str
    frequency_hz: float
    duration_minutes: int
    best_times: tuple[str, ...]
    target_states: tuple[str, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        """Return the declared protocol controls and editorial selection tags.

        Returns
        -------
        dict[str, Any]
            Declared catalogue controls with best_times and target_states converted from
            tuples to JSON lists.
        """
        return {
            "protocol_name": self.protocol_name,
            "internal_protocol_id": self.internal_protocol_id,
            "goal": self.goal,
            "frequency_hz": self.frequency_hz,
            "duration_minutes": self.duration_minutes,
            "description": self.description,
            "best_times": list(self.best_times),
            "target_states": list(self.target_states),
        }


PROTOCOL_LIBRARY: tuple[ARSISProtocolSpec, ...] = (
    ARSISProtocolSpec(
        protocol_name="alpha_relaxation",
        internal_protocol_id="instant_calm",
        goal="relaxation",
        frequency_hz=10.0,
        duration_minutes=20,
        best_times=("evening", "night"),
        target_states=("stressed", "anxious", "neutral"),
        description="Editorial 10 Hz, 20-minute suggestion for the relaxation goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="deep_theta_meditation",
        internal_protocol_id="hrv_coherence",
        goal="meditation",
        frequency_hz=6.0,
        duration_minutes=25,
        best_times=("early_morning", "evening"),
        target_states=("calm", "neutral"),
        description="Editorial 6 Hz, 25-minute suggestion for the meditation goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="beta_focus",
        internal_protocol_id="deep_focus",
        goal="focus",
        frequency_hz=18.0,
        duration_minutes=20,
        best_times=("morning", "afternoon"),
        target_states=("alert", "neutral"),
        description="Editorial 18 Hz, 20-minute suggestion for the focus goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="gamma_40hz_cognitive",
        internal_protocol_id="gamma_boost",
        goal="cognitive_enhancement",
        frequency_hz=40.0,
        duration_minutes=30,
        best_times=("morning", "afternoon"),
        target_states=("alert", "calm"),
        description="Declared 40 Hz suggestion under the legacy cognitive goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="gamma_40hz_clinical",
        internal_protocol_id="gamma_boost",
        goal="gamma_stimulation",
        frequency_hz=40.0,
        duration_minutes=60,
        best_times=("morning", "afternoon"),
        target_states=("alert", "neutral"),
        description="Legacy 60-minute 40 Hz suggestion; no clinical qualification.",
    ),
    ARSISProtocolSpec(
        protocol_name="delta_sleep_prep",
        internal_protocol_id="gentle_relax",
        goal="sleep",
        frequency_hz=2.0,
        duration_minutes=30,
        best_times=("night", "late_night"),
        target_states=("fatigued", "stressed", "neutral"),
        description="Editorial 2 Hz, 30-minute suggestion for the sleep-preparation goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="theta_creativity",
        internal_protocol_id="deep_focus",
        goal="creativity",
        frequency_hz=7.5,
        duration_minutes=20,
        best_times=("morning", "afternoon"),
        target_states=("calm", "neutral"),
        description="Editorial 7.5 Hz, 20-minute suggestion for the creativity goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="alpha_stress_relief",
        internal_protocol_id="instant_calm",
        goal="stress_relief",
        frequency_hz=10.0,
        duration_minutes=15,
        best_times=("afternoon", "evening"),
        target_states=("stressed", "anxious"),
        description="Editorial 10 Hz suggestion for a user-selected stress-relief goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="beta_energy_boost",
        internal_protocol_id="deep_focus",
        goal="energy",
        frequency_hz=22.0,
        duration_minutes=15,
        best_times=("morning", "afternoon"),
        target_states=("fatigued", "neutral"),
        description="Editorial 22 Hz, 15-minute suggestion for the alertness goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="smr_calm_focus",
        internal_protocol_id="deep_focus",
        goal="focus",
        frequency_hz=13.0,
        duration_minutes=25,
        best_times=("morning", "afternoon"),
        target_states=("calm", "neutral"),
        description="Editorial 13 Hz, 25-minute suggestion for the focus goal.",
    ),
    ARSISProtocolSpec(
        protocol_name="schumann_grounding",
        internal_protocol_id="instant_calm",
        goal="relaxation",
        frequency_hz=7.83,
        duration_minutes=20,
        best_times=("morning", "evening"),
        target_states=("stressed", "neutral"),
        description="Traditional grounding label with a declared 7.83 Hz beat.",
    ),
    ARSISProtocolSpec(
        protocol_name="alpha_theta_crossover",
        internal_protocol_id="hrv_coherence",
        goal="meditation",
        frequency_hz=8.0,
        duration_minutes=30,
        best_times=("early_morning", "night"),
        target_states=("calm", "neutral"),
        description="Editorial 8 Hz, 30-minute suggestion for the meditation goal.",
    ),
)
