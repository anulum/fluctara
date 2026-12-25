# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body Atlas
"""Body atlas: chakra system, acupuncture meridians, SCPN layer mapping.

Provides spatial mapping of entrainment effects across the body's energy
systems. Meridian data based on Traditional Chinese Medicine (WHO 2008
standardised points). Chakra system follows traditional Tantric model.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Chakra(StrEnum):
    """Canonical seven-chakra identifiers in ascending order."""

    ROOT = "root"
    SACRAL = "sacral"
    SOLAR_PLEXUS = "solar_plexus"
    HEART = "heart"
    THROAT = "throat"
    THIRD_EYE = "third_eye"
    CROWN = "crown"


@dataclass(frozen=True)
class ChakraInfo:
    """Static metadata describing one chakra and its SCPN layer mapping."""

    name: str
    sanskrit: str
    location: str
    frequency_hz: float
    colour: str
    element: str
    scpn_layers: tuple[int, ...]


CHAKRA_MAP: dict[Chakra, ChakraInfo] = {
    Chakra.ROOT: ChakraInfo(
        "Root", "Muladhara", "base of spine", 256.0, "#FF0000", "earth", (1, 2)
    ),
    Chakra.SACRAL: ChakraInfo(
        "Sacral", "Svadhisthana", "lower abdomen", 288.0, "#FF8C00", "water", (3,)
    ),
    Chakra.SOLAR_PLEXUS: ChakraInfo(
        "Solar Plexus", "Manipura", "upper abdomen", 320.0, "#FFD700", "fire", (4, 5)
    ),
    Chakra.HEART: ChakraInfo(
        "Heart", "Anahata", "centre of chest", 341.3, "#00FF00", "air", (6, 7)
    ),
    Chakra.THROAT: ChakraInfo("Throat", "Vishuddha", "throat", 384.0, "#00BFFF", "ether", (8, 9)),
    Chakra.THIRD_EYE: ChakraInfo(
        "Third Eye", "Ajna", "between eyebrows", 426.7, "#4B0082", "light", (10, 11, 12)
    ),
    Chakra.CROWN: ChakraInfo(
        "Crown", "Sahasrara", "top of head", 480.0, "#9400D3", "consciousness", (13, 14, 15, 16)
    ),
}


class Meridian(StrEnum):
    """Twelve principal Traditional Chinese Medicine meridian identifiers."""

    LUNG = "lung"
    LARGE_INTESTINE = "large_intestine"
    STOMACH = "stomach"
    SPLEEN = "spleen"
    HEART_M = "heart"
    SMALL_INTESTINE = "small_intestine"
    BLADDER = "bladder"
    KIDNEY = "kidney"
    PERICARDIUM = "pericardium"
    TRIPLE_BURNER = "triple_burner"
    GALLBLADDER = "gallbladder"
    LIVER = "liver"


@dataclass(frozen=True)
class MeridianInfo:
    """Static metadata describing one meridian and its two-hour peak window."""

    name: str
    abbreviation: str
    n_points: int
    element: str
    yin_yang: str
    peak_hour: tuple[int, int]


MERIDIAN_MAP: dict[Meridian, MeridianInfo] = {
    Meridian.LUNG: MeridianInfo("Lung", "LU", 11, "metal", "yin", (3, 5)),
    Meridian.LARGE_INTESTINE: MeridianInfo("Large Intestine", "LI", 20, "metal", "yang", (5, 7)),
    Meridian.STOMACH: MeridianInfo("Stomach", "ST", 45, "earth", "yang", (7, 9)),
    Meridian.SPLEEN: MeridianInfo("Spleen", "SP", 21, "earth", "yin", (9, 11)),
    Meridian.HEART_M: MeridianInfo("Heart", "HT", 9, "fire", "yin", (11, 13)),
    Meridian.SMALL_INTESTINE: MeridianInfo("Small Intestine", "SI", 19, "fire", "yang", (13, 15)),
    Meridian.BLADDER: MeridianInfo("Bladder", "BL", 67, "water", "yang", (15, 17)),
    Meridian.KIDNEY: MeridianInfo("Kidney", "KI", 27, "water", "yin", (17, 19)),
    Meridian.PERICARDIUM: MeridianInfo("Pericardium", "PC", 9, "fire", "yin", (19, 21)),
    Meridian.TRIPLE_BURNER: MeridianInfo("Triple Burner", "TB", 23, "fire", "yang", (21, 23)),
    Meridian.GALLBLADDER: MeridianInfo("Gallbladder", "GB", 44, "wood", "yang", (23, 1)),
    Meridian.LIVER: MeridianInfo("Liver", "LR", 14, "wood", "yin", (1, 3)),
}


@dataclass(frozen=True)
class AcuPoint:
    """Reference acupuncture point belonging to a meridian."""

    meridian: str
    point_id: str
    name: str
    location: str
    indication: str


ACUPUNCTURE_POINTS: list[AcuPoint] = [
    AcuPoint("LU", "LU-7", "Lieque", "wrist", "respiratory, headache"),
    AcuPoint("LI", "LI-4", "Hegu", "hand", "pain, immune, stress"),
    AcuPoint("ST", "ST-36", "Zusanli", "below knee", "digestion, energy, immune"),
    AcuPoint("SP", "SP-6", "Sanyinjiao", "inner ankle", "gynaecological, sleep, anxiety"),
    AcuPoint("HT", "HT-7", "Shenmen", "wrist", "anxiety, insomnia, emotional"),
    AcuPoint("SI", "SI-3", "Houxi", "hand", "neck pain, mental clarity"),
    AcuPoint("BL", "BL-23", "Shenshu", "lower back", "kidney, fatigue, lower back"),
    AcuPoint("KI", "KI-3", "Taixi", "inner ankle", "kidney, adrenal, vitality"),
    AcuPoint("PC", "PC-6", "Neiguan", "inner forearm", "nausea, anxiety, chest"),
    AcuPoint("TB", "TB-5", "Waiguan", "outer forearm", "headache, immune, ear"),
    AcuPoint("GB", "GB-20", "Fengchi", "base of skull", "headache, neck, eyes"),
    AcuPoint("LR", "LR-3", "Taichong", "foot dorsum", "stress, anger, headache"),
    AcuPoint("GV", "GV-20", "Baihui", "crown of head", "mental clarity, consciousness"),
    AcuPoint("CV", "CV-6", "Qihai", "below navel", "energy, vitality, core strength"),
]


def _build_meridian_by_hour() -> tuple[Meridian, ...]:
    """Map each local hour in ``0..23`` to its active meridian."""
    by_hour: dict[int, Meridian] = {}
    for meridian, info in MERIDIAN_MAP.items():
        start, end = info.peak_hour
        hours = tuple(range(start, end)) if start <= end else (*range(start, 24), *range(0, end))
        for slot in hours:
            by_hour[slot] = meridian
    return tuple(by_hour[slot] for slot in range(24))


_MERIDIAN_BY_HOUR: tuple[Meridian, ...] = _build_meridian_by_hour()


class BodyAtlas:
    """Query catalogue for chakras, meridians, acupoints, and SCPN layers."""

    def get_chakras(self) -> list[dict[str, Any]]:
        """Return all seven chakra definitions as dictionaries."""
        return [
            {
                "id": c.value,
                "name": info.name,
                "sanskrit": info.sanskrit,
                "location": info.location,
                "frequency_hz": info.frequency_hz,
                "colour": info.colour,
                "element": info.element,
                "scpn_layers": list(info.scpn_layers),
                "evidence_class": "esoteric_tradition",
            }
            for c, info in CHAKRA_MAP.items()
        ]

    def get_chakra(self, chakra_id: str) -> dict[str, Any] | None:
        """Return one chakra definition by identifier, or ``None`` if unknown."""
        try:
            c = Chakra(chakra_id)
        except ValueError:
            return None
        info = CHAKRA_MAP[c]
        return {
            "id": c.value,
            "name": info.name,
            "sanskrit": info.sanskrit,
            "location": info.location,
            "frequency_hz": info.frequency_hz,
            "colour": info.colour,
            "element": info.element,
            "scpn_layers": list(info.scpn_layers),
            "evidence_class": "esoteric_tradition",
        }

    def get_meridians(self) -> list[dict[str, Any]]:
        """Return all twelve meridian definitions as dictionaries."""
        return [
            {
                "id": m.value,
                "name": info.name,
                "abbreviation": info.abbreviation,
                "n_points": info.n_points,
                "element": info.element,
                "yin_yang": info.yin_yang,
                "peak_hour_start": info.peak_hour[0],
                "evidence_class": "cultural_tradition",
                "peak_hour_end": info.peak_hour[1],
            }
            for m, info in MERIDIAN_MAP.items()
        ]

    def get_meridian(self, meridian_id: str) -> dict[str, Any] | None:
        """Return one meridian definition by identifier, or ``None`` if unknown."""
        try:
            m = Meridian(meridian_id)
        except ValueError:
            return None
        info = MERIDIAN_MAP[m]
        return {
            "id": m.value,
            "name": info.name,
            "abbreviation": info.abbreviation,
            "n_points": info.n_points,
            "element": info.element,
            "yin_yang": info.yin_yang,
            "peak_hour_start": info.peak_hour[0],
            "evidence_class": "cultural_tradition",
            "peak_hour_end": info.peak_hour[1],
        }

    def get_acupoints(self, meridian_abbr: str | None = None) -> list[dict[str, Any]]:
        """Return reference acupoints, optionally filtered by meridian abbreviation."""
        points = ACUPUNCTURE_POINTS
        if meridian_abbr:
            points = [p for p in points if p.meridian == meridian_abbr.upper()]
        return [
            {
                "meridian": p.meridian,
                "point_id": p.point_id,
                "name": p.name,
                "location": p.location,
                "indication": p.indication,
            }
            for p in points
        ]

    def active_meridian_for_hour(self, hour: int) -> dict[str, Any] | None:
        """Return the active meridian for ``hour`` modulo 24."""
        return self.get_meridian(_MERIDIAN_BY_HOUR[hour % 24].value)

    def scpn_layer_to_chakra(self, layer: int) -> dict[str, Any] | None:
        """Return the chakra mapped to SCPN ``layer``, or ``None`` if out of range."""
        for c, info in CHAKRA_MAP.items():
            if layer in info.scpn_layers:
                return self.get_chakra(c.value)
        return None
