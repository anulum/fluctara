# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Preset management — built-in and user-created protocol presets."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PresetCategory(StrEnum):
    RELAXATION = "relaxation"
    SLEEP = "sleep"
    FOCUS = "focus"
    MEDITATION = "meditation"
    CLINICAL = "clinical"
    EXPERIMENTAL = "experimental"
    CUSTOM = "custom"


class EvidenceLevel(StrEnum):
    STRONG = "strong"
    MODERATE = "moderate"
    EMERGING = "emerging"
    ANECDOTAL = "anecdotal"
    CUSTOM = "custom"


@dataclass
class Preset:
    preset_id: str
    name: str
    description: str
    category: PresetCategory
    beat_frequency: float
    carrier_frequency: float
    duration_min: int
    modulation_depth: float = 0.8
    fade_in_s: float = 10.0
    fade_out_s: float = 10.0
    evidence: EvidenceLevel = EvidenceLevel.CUSTOM
    references: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    contraindications: list[str] = field(default_factory=list)
    created_by: str = "system"


BUILT_IN: dict[str, Preset] = {
    "deep_relaxation": Preset(
        "deep_relaxation",
        "Deep Relaxation",
        "Alpha-range binaural beats for calm",
        PresetCategory.RELAXATION,
        10.0,
        200.0,
        20,
        evidence=EvidenceLevel.STRONG,
        references=["Wahbeh et al. 2007"],
    ),
    "sleep_induction": Preset(
        "sleep_induction",
        "Sleep Induction",
        "Delta-range for sleep onset",
        PresetCategory.SLEEP,
        2.0,
        100.0,
        45,
        evidence=EvidenceLevel.MODERATE,
        references=["Abeln et al. 2014"],
    ),
    "focus_attention": Preset(
        "focus_attention",
        "Focus & Attention",
        "Beta-range for concentration",
        PresetCategory.FOCUS,
        16.0,
        250.0,
        25,
        evidence=EvidenceLevel.MODERATE,
    ),
    "theta_meditation": Preset(
        "theta_meditation",
        "Theta Meditation",
        "Theta-range for deep meditation",
        PresetCategory.MEDITATION,
        6.0,
        180.0,
        30,
        evidence=EvidenceLevel.STRONG,
        references=["Lavallee et al. 2011"],
    ),
    "gamma_40hz": Preset(
        "gamma_40hz",
        "40Hz Gamma",
        "MIT protocol for neural health",
        PresetCategory.CLINICAL,
        40.0,
        250.0,
        60,
        evidence=EvidenceLevel.STRONG,
        references=["Iaccarino et al., Nature 2016"],
        contraindications=["photosensitive epilepsy"],
    ),
    "instant_calm": Preset(
        "instant_calm",
        "Instant Calm",
        "Quick alpha session for stress relief",
        PresetCategory.RELAXATION,
        10.0,
        200.0,
        10,
        evidence=EvidenceLevel.MODERATE,
    ),
    "creativity_boost": Preset(
        "creativity_boost",
        "Creativity Boost",
        "Alpha-theta border for insight",
        PresetCategory.FOCUS,
        7.5,
        200.0,
        20,
        evidence=EvidenceLevel.EMERGING,
    ),
}


class PresetManager:
    def __init__(self) -> None:
        self._user_presets: dict[str, Preset] = {}

    def get_builtin(self) -> dict[str, Preset]:
        return dict(BUILT_IN)

    def get_preset(self, preset_id: str) -> Preset | None:
        return BUILT_IN.get(preset_id) or self._user_presets.get(preset_id)

    def list_all(self, category: PresetCategory | None = None) -> list[Preset]:
        all_presets = list(BUILT_IN.values()) + list(self._user_presets.values())
        if category:
            all_presets = [p for p in all_presets if p.category == category]
        return all_presets

    def create_user_preset(
        self,
        name: str,
        beat_frequency: float,
        carrier_frequency: float,
        duration_min: int,
        category: str = "custom",
        user_id: str = "anonymous",
        **kwargs: Any,
    ) -> Preset:
        preset = Preset(
            preset_id=uuid.uuid4().hex[:12],
            name=name,
            description=kwargs.get("description", ""),
            category=PresetCategory(category),
            beat_frequency=beat_frequency,
            carrier_frequency=carrier_frequency,
            duration_min=duration_min,
            modulation_depth=kwargs.get("modulation_depth", 0.8),
            created_by=user_id,
            tags=kwargs.get("tags", []),
        )
        self._user_presets[preset.preset_id] = preset
        return preset

    def delete_user_preset(self, preset_id: str) -> bool:
        return self._user_presets.pop(preset_id, None) is not None

    def search(self, query: str) -> list[Preset]:
        q = query.lower()
        return [
            p
            for p in self.list_all()
            if q in p.name.lower() or q in p.description.lower() or any(q in t for t in p.tags)
        ]
